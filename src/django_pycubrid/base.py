"""Django backend for CUBRID using pycubrid's DB-API connection."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ImproperlyConfigured
from django.db import NotSupportedError
from django.db.backends.base.base import BaseDatabaseWrapper

from . import database
from .client import DatabaseClient
from .creation import DatabaseCreation
from .features import DatabaseFeatures
from .introspection import DatabaseIntrospection
from .operations import PARAMETER_TOKEN, DatabaseOperations
from .schema import DatabaseSchemaEditor
from .validation import DatabaseValidation

if TYPE_CHECKING:
    from pycubrid.connection import Connection as DriverConnection
    from pycubrid.cursor import Cursor as DriverCursor


def convert_placeholders(sql: str) -> str:
    # Django escapes a literal percent as %% when parameters are supplied.
    return PARAMETER_TOKEN.sub(lambda match: "%" if match[0] == "%%" else "?", sql)


class Cursor:
    def __init__(self, cursor: DriverCursor) -> None:
        self.cursor = cursor
        # The SQL and parameters the last execute() received, after any execute
        # wrappers (connection.execute_wrapper()) changed them; see
        # take_last_statement().
        self._last_statement: tuple[str, Any] | None = None

    def execute(self, sql: str, params: Sequence[Any] | Mapping[str, Any] | None = None) -> Cursor:
        # A copy of a list, so a wrapper that changes it afterwards doesn't change
        # what is reported.
        self._last_statement = (sql, list(params) if isinstance(params, list) else params)
        if params is None:
            self.cursor.execute(sql)
        else:
            if isinstance(params, Mapping):
                raise NotSupportedError("Use positional %s parameters with CUBRID.")
            self.cursor.execute(convert_placeholders(sql), params)
        return self

    def take_last_statement(self) -> tuple[str, Any] | None:
        """Return and forget the statement that the last execute() received.

        For DatabaseOperations.last_executed_query(): Django's debug cursor passes it
        the SQL as it was before execute wrappers ran, and calls it once after each
        execute(), also when a wrapper stopped the call before it reached this
        cursor. Forgetting the statement once it is reported means such a call is
        reported with its own SQL, never with the previous statement's.
        """
        statement, self._last_statement = self._last_statement, None
        return statement

    def executemany(self, sql: str, param_list: Sequence[Sequence[Any]]) -> Cursor:
        self.cursor.executemany(convert_placeholders(sql), param_list)
        return self

    def __iter__(self) -> Iterator[tuple[Any, ...]]:
        return iter(self.cursor)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.cursor, name)


class DatabaseWrapper(BaseDatabaseWrapper):
    vendor = "cubrid"
    display_name = "CUBRID"
    Database = database
    client_class = DatabaseClient
    creation_class = DatabaseCreation
    validation_class = DatabaseValidation
    features_class = DatabaseFeatures
    ops_class = DatabaseOperations
    introspection_class = DatabaseIntrospection
    SchemaEditorClass = DatabaseSchemaEditor

    data_types = {
        "AutoField": "INTEGER AUTO_INCREMENT",
        "BigAutoField": "BIGINT AUTO_INCREMENT",
        "SmallAutoField": "SMALLINT AUTO_INCREMENT",
        "BooleanField": "SMALLINT",
        "SmallIntegerField": "SMALLINT",
        "IntegerField": "INTEGER",
        "BigIntegerField": "BIGINT",
        "CharField": "VARCHAR(%(max_length)s)",
        "TextField": "VARCHAR(1073741823)",
        "DateField": "DATE",
        "DateTimeField": "DATETIME",
        "TimeField": "TIME",
        "DecimalField": "NUMERIC(%(max_digits)s, %(decimal_places)s)",
        "FloatField": "DOUBLE",
        "SlugField": "VARCHAR(%(max_length)s)",
        "FileField": "VARCHAR(%(max_length)s)",
        "FilePathField": "VARCHAR(%(max_length)s)",
        # Django stores UUIDs as 32 hex characters when there is no native type.
        "UUIDField": "CHAR(32)",
        # BIT VARYING holds up to 1,073,741,823 bits (about 128 MiB) inline; BLOB would
        # return LOB handles instead of bytes.
        "BinaryField": "BIT VARYING",
        # Microseconds, as on other backends without a native interval type.
        "DurationField": "BIGINT",
        # CUBRID accepts CHECK constraints but doesn't enforce them, so the positive
        # fields get no database-level check; see DatabaseFeatures.
        "PositiveSmallIntegerField": "SMALLINT",
        "PositiveIntegerField": "INTEGER",
        "PositiveBigIntegerField": "BIGINT",
        "GenericIPAddressField": "VARCHAR(39)",
    }
    # CUBRID's LIKE is case-sensitive, and backslash is an ordinary character in string
    # literals, so '\\' below is a one-character escape. Case-insensitive lookups compare
    # UPPER() of both sides (see DatabaseOperations.lookup_cast). iexact is an equality
    # test, as on PostgreSQL and Oracle, so wildcards in a value or in another column
    # never act as patterns. REGEXP is case-insensitive unless BINARY is given.
    operators = {
        "exact": "= %s",
        "iexact": "= UPPER(%s)",
        "contains": "LIKE %s ESCAPE '\\'",
        "icontains": "LIKE UPPER(%s) ESCAPE '\\'",
        "regex": "REGEXP BINARY %s",
        "iregex": "REGEXP %s",
        "gt": "> %s",
        "gte": ">= %s",
        "lt": "< %s",
        "lte": "<= %s",
        "startswith": "LIKE %s ESCAPE '\\'",
        "endswith": "LIKE %s ESCAPE '\\'",
        "istartswith": "LIKE UPPER(%s) ESCAPE '\\'",
        "iendswith": "LIKE UPPER(%s) ESCAPE '\\'",
    }
    # Used when the right-hand side is an expression such as F() rather than a value:
    # escape its wildcards in SQL, then add the pattern's own wildcards.
    pattern_esc = r"REPLACE(REPLACE(REPLACE({}, '\', '\\'), '%%', '\%%'), '_', '\_')"
    pattern_ops = {
        "contains": r"LIKE '%%' || {} || '%%' ESCAPE '\'",
        "icontains": r"LIKE '%%' || UPPER({}) || '%%' ESCAPE '\'",
        "startswith": r"LIKE {} || '%%' ESCAPE '\'",
        "istartswith": r"LIKE UPPER({}) || '%%' ESCAPE '\'",
        "endswith": r"LIKE '%%' || {} ESCAPE '\'",
        "iendswith": r"LIKE '%%' || UPPER({}) ESCAPE '\'",
    }

    def get_connection_params(self) -> dict[str, Any]:
        settings = self.settings_dict
        if not settings["NAME"]:
            raise ImproperlyConfigured(f"Set DATABASES[{self.alias!r}]['NAME'].")
        return {
            "host": settings["HOST"] or "localhost",
            "port": int(settings["PORT"] or 33000),
            "database": settings["NAME"],
            "user": settings["USER"] or "dba",
            "password": settings["PASSWORD"],
            **settings["OPTIONS"],
        }

    @property
    def driver(self) -> DriverConnection:
        """The open pycubrid connection.

        Django's stubs type ``connection`` as ``Any``; calls into the driver go through
        this property so that mypy checks them against pycubrid's own signatures.
        """
        if self.connection is None:
            raise self.Database.InterfaceError(
                f"The CUBRID connection for {self.alias!r} is not open."
            )
        return cast("DriverConnection", self.connection)

    def get_new_connection(self, conn_params: dict[str, Any]) -> DriverConnection:
        return self.Database.connect(**conn_params)

    def get_database_version(self) -> tuple[int, ...]:
        version = self.driver.get_server_version()
        match = re.search(r"\d+(?:\.\d+)+", version)
        if match is None:
            raise NotSupportedError(f"Unrecognized CUBRID server version {version!r}.")
        return tuple(int(part) for part in match[0].split("."))

    def create_cursor(self, name: str | None = None) -> Cursor:
        return Cursor(self.driver.cursor())

    def _set_autocommit(self, autocommit: bool) -> None:
        with self.wrap_database_errors:
            self.driver.autocommit = autocommit

    def _savepoint_commit(self, sid: str) -> None:
        # CUBRID has no RELEASE SAVEPOINT; a savepoint lives until the transaction ends.
        # Record a placeholder, as Django's Oracle backend does, so query counts match
        # backends that do release savepoints.
        if self.queries_logged:
            self.queries_log.append(
                {
                    "sql": f"-- RELEASE SAVEPOINT {self.ops.quote_name(sid)} (faked)",
                    "time": "0.000",
                }
            )

    def is_usable(self) -> bool:
        try:
            return self.driver.ping(reconnect=False)
        except self.Database.Error:
            return False
