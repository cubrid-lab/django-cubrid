"""Test database handling for ``manage.py test``.

CUBRID creates databases with the ``cubrid createdb`` utility on the server host and
rejects SQL ``CREATE DATABASE``. This backend therefore never creates or drops a
database. ``DATABASES[alias]["TEST"]["NAME"]`` must name an existing, empty CUBRID
database other than ``NAME``. The test runner migrates into it, and on teardown drops
only the tables that Django created there.

The first run creates a marker table, ``django_pycubrid_test_marker``, in the test
database. ``--keepdb`` reuses a non-empty database only when it has that marker, so a
``TEST NAME`` that points at a real database by mistake is refused before anything
changes it.

The marker is recognised by its exact layout as well as its name: one ``created_at
DATETIME`` column that allows NULL, and no rows. The runner never writes to it, so a
marker made by an earlier version, or by hand as the README shows, still matches. A
table or view with the marker's name that doesn't match isn't the runner's: the runner
refuses the database and never drops that table.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.base.creation import BaseDatabaseCreation
from django.db.backends.utils import CursorWrapper


# Marks a database that the test runner prepared; --keepdb reuses only such a database.
TEST_MARKER_TABLE = "django_pycubrid_test_marker"
TEST_MARKER_DDL = f"CREATE TABLE {TEST_MARKER_TABLE} (created_at DATETIME)"
# db_attribute rows (attr_name, attr_type, data_type, is_nullable) of that table.
_TEST_MARKER_COLUMNS = [("created_at", "INSTANCE", "DATETIME", "YES")]


class DatabaseCreation(BaseDatabaseCreation):
    # The test database that _create_test_db() prepared in this process, if any.
    _prepared_test_db: str | None = None

    def _get_test_db_name(self) -> str:
        # Django also calls this from test_db_signature() for every alias, even when no
        # test needs a database, so it must not raise. _validated_test_name() does the
        # checks before anything touches a database.
        test_name: str | None = self.connection.settings_dict["TEST"]["NAME"]
        return test_name or ""

    def _validated_test_name(self) -> str:
        settings_dict = self.connection.settings_dict
        alias = self.connection.alias
        test_name: str | None = settings_dict["TEST"]["NAME"]
        if not test_name:
            raise ImproperlyConfigured(
                f"Set DATABASES[{alias!r}]['TEST']['NAME'] to an existing, empty CUBRID "
                "database. CUBRID can't create databases from SQL, so the test runner "
                "uses a database that you create with `cubrid createdb`."
            )
        return test_name

    def _create_test_db(self, verbosity: int, autoclobber: bool, keepdb: bool = False) -> str:
        test_name = self._validated_test_name()
        if test_name == self.connection.settings_dict["NAME"]:
            raise ImproperlyConfigured(
                f"DATABASES[{self.connection.alias!r}]['TEST']['NAME'] must differ from "
                "NAME; the test runner drops the tables it creates there."
            )
        alias = self.connection.alias
        with self._test_connection(test_name) as test_connection:
            with test_connection.cursor() as cursor:
                own = test_connection.introspection.get_table_list(cursor)
                kinds = {info.name.lower(): info.type for info in own}
                if kinds.get(TEST_MARKER_TABLE) == "v":
                    raise ImproperlyConfigured(
                        f"The test database {test_name!r} for alias {alias!r} has a view "
                        f"named {TEST_MARKER_TABLE}, not the table that the test runner "
                        "creates, so it may not be a test database. Check TEST NAME."
                    )
                marked = TEST_MARKER_TABLE in kinds
                if marked and not _is_runner_marker(cursor, self.connection.ops.quote_name):
                    # Checked before any statement that changes the database, and with
                    # or without --keepdb: a same-named table isn't the runner's.
                    raise ImproperlyConfigured(
                        f"The test database {test_name!r} for alias {alias!r} has a table "
                        f"named {TEST_MARKER_TABLE} that the test runner didn't create (its "
                        "marker has a single created_at DATETIME column and no rows), so "
                        "it may not be a test database. Check TEST NAME."
                    )
                # A database with only the marker is one an earlier run left empty.
                # Another owner's tables count too: a DBA sees them in the catalog, and
                # they show that the database is in use.
                others = sorted(
                    info.name for info in own if info.name.lower() != TEST_MARKER_TABLE
                ) + _other_owners_classes(cursor)
                shown = ", ".join(others[:5]) + (", ..." if len(others) > 5 else "")
                if others and not keepdb:
                    raise ImproperlyConfigured(
                        f"The test database {test_name!r} for alias {alias!r} is not empty "
                        f"({len(others)} tables: {shown}). Empty it, or run the tests with "
                        "--keepdb to reuse it."
                    )
                if others and not marked:
                    # Checked before any statement that changes the database.
                    raise ImproperlyConfigured(
                        f"Refusing to reuse {test_name!r} for alias {alias!r} with --keepdb: "
                        f"it has {len(others)} tables ({shown}) but no "
                        f"{TEST_MARKER_TABLE} table, which the test runner creates in a "
                        "test database it prepared, so it may not be a test database. "
                        "Check TEST NAME. If it is your test database, empty it and run the "
                        "tests once without --keepdb, or create the marker yourself: "
                        f"{TEST_MARKER_DDL}."
                    )
                if not marked:
                    cursor.execute(
                        f"CREATE TABLE {self.connection.ops.quote_name(TEST_MARKER_TABLE)} "
                        "(created_at DATETIME)"
                    )
        # Teardown only drops tables in a database that this object prepared.
        self._prepared_test_db = test_name
        return test_name

    def _clone_test_db(self, suffix: str, verbosity: int, keepdb: bool = False) -> None:
        raise NotImplementedError(
            "CUBRID test databases can't be cloned; run the tests without --parallel."
        )

    def _destroy_test_db(self, test_database_name: str, verbosity: int) -> None:
        # destroy_test_db() passes the connection's current NAME, so comparing the two
        # proves nothing. Drop tables only in the configured TEST NAME, and only after
        # _create_test_db() prepared that database in this process.
        test_name = self._validated_test_name()
        if test_database_name != test_name or self._prepared_test_db != test_name:
            raise ImproperlyConfigured(
                f"Refusing to drop tables in {test_database_name!r}: only the test database "
                f"{test_name!r} that this run prepared is cleaned up."
            )
        introspection = self.connection.introspection
        with self.connection.cursor() as cursor:
            own = introspection.get_table_list(cursor)
            existing = {info.name for info in own}
            # CUBRID stores identifiers in lower case, so compare case-insensitively.
            created = {
                name.lower() for name in introspection.django_table_names(include_views=True)
            }
            created.add("django_migrations")
            created.update(name.lower() for name in _cache_tables())
            # The marker's name is left to the check below, even if a model or a cache
            # uses it.
            created.discard(TEST_MARKER_TABLE)
            to_drop = sorted(name for name in existing if name.lower() in created)
            # The marker goes with the last table of any owner: a database that tables
            # Django didn't create keep non-empty stays recognisable to --keepdb. A
            # same-named table that isn't the runner's marker is never dropped.
            markers = {
                info.name
                for info in own
                if info.type == "t" and info.name.lower() == TEST_MARKER_TABLE
            }
            if markers and not _is_runner_marker(cursor, self.connection.ops.quote_name):
                markers = set()
            others = existing - markers
            other_owners = _other_owners_classes(cursor)
            if others <= set(to_drop) and not other_owners:
                to_drop += sorted(markers)
            if to_drop:
                names = ", ".join(self.connection.ops.quote_name(name) for name in to_drop)
                cursor.execute(f"DROP TABLE IF EXISTS {names} CASCADE CONSTRAINTS")
            remaining = (
                sorted(
                    name
                    for name in introspection.table_names(cursor, include_views=True)
                    if name not in markers
                )
                + other_owners
            )
        self.connection.close()
        self._prepared_test_db = None
        if remaining and verbosity >= 1:
            kept_marker = (
                f", and kept the {TEST_MARKER_TABLE} table so that --keepdb can reuse it"
                if markers
                else ""
            )
            self.log(
                f"Left {len(remaining)} tables in {test_database_name!r} that Django didn't "
                f"create ({', '.join(remaining)}){kept_marker}; a run without --keepdb "
                "needs those tables removed."
            )

    @contextmanager
    def _test_connection(self, database_name: str) -> Iterator[BaseDatabaseWrapper]:
        """A separate connection to ``database_name``, closed afterwards."""
        test_connection = self.connection.copy()
        test_connection.settings_dict["NAME"] = database_name
        try:
            try:
                test_connection.ensure_connection()
            except DatabaseError as exc:
                raise ImproperlyConfigured(
                    f"Can't connect to the test database {database_name!r}: it may not "
                    "exist, may not be started, or the credentials may be wrong. Create it "
                    "on the CUBRID server with `cubrid createdb` and start it "
                    f"({exc})."
                ) from exc
            yield test_connection
        finally:
            test_connection.close()


def _is_runner_marker(cursor: CursorWrapper, quote_name: Callable[[str], str]) -> bool:
    """Whether the connected user's TEST_MARKER_TABLE is the table the runner creates.

    The runner's marker has exactly one column, ``created_at DATETIME`` (nullable), and
    no rows; a table that only shares its name differs in one of these.
    """
    cursor.execute(
        "SELECT attr_name, attr_type, data_type, is_nullable FROM db_attribute "
        "WHERE class_name = %s AND owner_name = CURRENT_USER ORDER BY def_order",
        [TEST_MARKER_TABLE],
    )
    if [tuple(row) for row in cursor.fetchall()] != _TEST_MARKER_COLUMNS:
        return False
    cursor.execute(f"SELECT COUNT(*) FROM {quote_name(TEST_MARKER_TABLE)}")
    row = cursor.fetchone()
    return row is not None and row[0] == 0


def _other_owners_classes(cursor: CursorWrapper) -> list[str]:
    """Tables and views of owners other than the connected user, as owner.name.

    Introspection lists only the connected user's tables, but the test database must be
    empty for every owner before the runner marks it, and keeps its marker while any
    owner's tables remain.
    """
    cursor.execute(
        "SELECT owner_name, class_name FROM db_class "
        "WHERE is_system_class = 'NO' AND owner_name <> CURRENT_USER"
    )
    return sorted(f"{owner.lower()}.{name}" for owner, name in cursor.fetchall())


def _cache_tables() -> set[str]:
    """Tables that ``createcachetable`` makes for database caches."""
    return {
        cache["LOCATION"]
        for cache in settings.CACHES.values()
        if cache.get("BACKEND") == "django.core.cache.backends.db.DatabaseCache"
    }
