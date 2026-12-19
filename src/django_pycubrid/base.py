"""Django backend for CUBRID using pycubrid's DB-API connection."""

import re
from collections.abc import Mapping

import pycubrid
from django.core.exceptions import ImproperlyConfigured
from django.db import NotSupportedError
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.base.client import BaseDatabaseClient
from django.db.backends.base.creation import BaseDatabaseCreation
from django.db.backends.base.validation import BaseDatabaseValidation

from .features import DatabaseFeatures
from .introspection import DatabaseIntrospection
from .operations import DatabaseOperations
from .schema import DatabaseSchemaEditor


_PARAMETER_TOKEN = re.compile(r"%%|%s")


def convert_placeholders(sql):
    # Django escapes a literal percent as %% when parameters are supplied.
    return _PARAMETER_TOKEN.sub(lambda match: "%" if match[0] == "%%" else "?", sql)


class Cursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, sql, params=None):
        if params is None:
            self.cursor.execute(sql)
        else:
            if isinstance(params, Mapping):
                raise NotSupportedError("Use positional %s parameters with CUBRID.")
            self.cursor.execute(convert_placeholders(sql), params)
        return self

    def executemany(self, sql, param_list):
        self.cursor.executemany(convert_placeholders(sql), param_list)
        return self

    def __iter__(self):
        return iter(self.cursor)

    def __getattr__(self, name):
        return getattr(self.cursor, name)


class DatabaseWrapper(BaseDatabaseWrapper):
    vendor = "cubrid"
    display_name = "CUBRID"
    Database = pycubrid
    client_class = BaseDatabaseClient
    creation_class = BaseDatabaseCreation
    validation_class = BaseDatabaseValidation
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
    }
    operators = {
        "exact": "= %s",
        "gt": "> %s",
        "gte": ">= %s",
        "lt": "< %s",
        "lte": "<= %s",
    }

    def get_connection_params(self):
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

    def get_new_connection(self, conn_params):
        return self.Database.connect(**conn_params)

    def get_database_version(self):
        version = self.connection.get_server_version()
        match = re.search(r"\d+(?:\.\d+)+", version)
        if match is None:
            raise NotSupportedError(f"Unrecognized CUBRID server version {version!r}.")
        return tuple(int(part) for part in match[0].split("."))

    def create_cursor(self, name=None):
        return Cursor(self.connection.cursor())

    def _set_autocommit(self, autocommit):
        with self.wrap_database_errors:
            self.connection.autocommit = autocommit

    def is_usable(self):
        try:
            return self.connection.ping(reconnect=False)
        except self.Database.Error:
            return False
