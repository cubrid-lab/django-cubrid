from unittest import TestCase
from unittest.mock import Mock

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

from django.db import NotSupportedError, connections

from django_pycubrid.base import Cursor, convert_placeholders


class BackendTests(TestCase):
    def test_engine_loads_without_connecting(self):
        db = connections["default"]
        self.assertEqual(db.vendor, "cubrid")
        self.assertEqual(db.get_connection_params()["database"], "sample")
        self.assertEqual(db.get_connection_params()["port"], 33000)
        self.assertIsNone(db.connection)

    def test_percent_escapes_and_placeholders(self):
        self.assertEqual(convert_placeholders("SELECT '%%s', %s"), "SELECT '%s', ?")

    def test_raw_sql_keeps_percent_without_parameters(self):
        driver = Mock()
        Cursor(driver).execute("SELECT '%'")
        driver.execute.assert_called_once_with("SELECT '%'")

    def test_bound_values_stay_separate_from_sql(self):
        driver = Mock()
        Cursor(driver).execute("SELECT %s", ("O'Reilly",))
        driver.execute.assert_called_once_with("SELECT ?", ("O'Reilly",))

    def test_named_parameters_fail_explicitly(self):
        driver = Mock()
        with self.assertRaises(NotSupportedError):
            Cursor(driver).execute("SELECT %(name)s", {"name": "x"})
        driver.execute.assert_not_called()


class BackendWiringTests(TestCase):
    def test_wrapper_selects_the_component_modules(self):
        from django_pycubrid import base, features, introspection, operations, schema

        db = connections["default"]
        self.assertIsInstance(db, base.DatabaseWrapper)
        self.assertIs(base.DatabaseWrapper.features_class, features.DatabaseFeatures)
        self.assertIs(base.DatabaseWrapper.ops_class, operations.DatabaseOperations)
        self.assertIs(base.DatabaseWrapper.introspection_class, introspection.DatabaseIntrospection)
        self.assertIs(base.DatabaseWrapper.SchemaEditorClass, schema.DatabaseSchemaEditor)
        self.assertIsInstance(db.features, features.DatabaseFeatures)
        self.assertIsInstance(db.ops, operations.DatabaseOperations)
        self.assertIsInstance(db.introspection, introspection.DatabaseIntrospection)
        self.assertIsNone(db.connection)

    def test_wrapper_identity_is_unchanged(self):
        import pycubrid
        from django.db.backends.base.validation import BaseDatabaseValidation

        from django_pycubrid.client import DatabaseClient
        from django_pycubrid.creation import DatabaseCreation

        db = connections["default"]
        self.assertEqual((db.vendor, db.display_name), ("cubrid", "CUBRID"))
        from django_pycubrid import database

        self.assertIs(db.Database, database)
        for name in ("Error", "DatabaseError", "OperationalError", "IntegrityError"):
            self.assertIs(getattr(db.Database, name), getattr(pycubrid, name))
        self.assertIs(db.client_class, DatabaseClient)
        self.assertIs(db.creation_class, DatabaseCreation)
        self.assertIs(db.validation_class, BaseDatabaseValidation)

    def test_feature_values_are_unchanged(self):
        expected = {
            "minimum_database_version": (11, 4),
            "can_rollback_ddl": False,
            "supports_transactions": True,
            "supports_sequence_reset": False,
            "can_introspect_default": False,
            "can_introspect_foreign_keys": True,
            "uses_savepoints": True,
            "can_release_savepoints": False,
            "supports_default_keyword_in_insert": False,
            "supports_paramstyle_pyformat": False,
            "bare_select_suffix": " FROM db_root",
            "ignores_table_name_case": True,
            "supports_timezones": False,
            "supports_json_field": False,
            "supports_over_clause": False,
            "supports_select_intersection": False,
            "supports_select_difference": False,
        }
        features = connections["default"].features
        for name, value in expected.items():
            with self.subTest(feature=name):
                self.assertEqual(getattr(features, name), value)
