"""Safety checks for test database handling, without a database server."""

from unittest import TestCase
from unittest.mock import Mock, patch

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

import pycubrid
from django.core.exceptions import ImproperlyConfigured
from django.db.utils import ConnectionHandler

from django_pycubrid.base import DatabaseWrapper
from django_pycubrid.creation import DatabaseCreation

ALIAS = "creation"


def make_wrapper(**database):
    databases = ConnectionHandler().configure_settings(
        {
            "default": {"ENGINE": "django_pycubrid", "NAME": "sample"},
            ALIAS: {"ENGINE": "django_pycubrid", "NAME": "app", **database},
        }
    )
    return DatabaseWrapper(databases[ALIAS], alias=ALIAS)


def fake_driver(*table_lists):
    """A driver connection whose catalog query returns each list of tables in turn."""
    cursor = Mock(name="driver cursor")
    cursor.fetchall.side_effect = [[(name, "CLASS") for name in tables] for tables in table_lists]
    connection = Mock(name="driver connection")
    connection.cursor.return_value = cursor
    connection.get_server_version.return_value = "11.4.7.1995"
    return connection, cursor


class TestDatabaseNameTests(TestCase):
    def test_wrapper_uses_the_cubrid_creation_class(self):
        self.assertIsInstance(make_wrapper().creation, DatabaseCreation)

    def test_missing_test_name_fails_before_any_sql(self):
        wrapper = make_wrapper()
        with patch.object(pycubrid, "connect") as connect:
            with self.assertRaisesRegex(ImproperlyConfigured, r"\['TEST'\]\['NAME'\]"):
                wrapper.creation.create_test_db(verbosity=0)
        connect.assert_not_called()

    def test_test_name_equal_to_name_is_refused(self):
        wrapper = make_wrapper(TEST={"NAME": "app"})
        with patch.object(pycubrid, "connect") as connect:
            with self.assertRaisesRegex(ImproperlyConfigured, "must differ from NAME"):
                wrapper.creation.create_test_db(verbosity=0)
        connect.assert_not_called()

    def test_signature_does_not_require_a_test_name(self):
        # Django builds signatures for every alias, also for runs without database tests.
        self.assertEqual(make_wrapper().creation.test_db_signature()[-1], "")

    def test_signature_uses_the_configured_test_name(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        self.assertEqual(wrapper.creation.test_db_signature()[-1], "app_test")


class CreateTests(TestCase):
    def test_empty_test_database_is_used(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, cursor = fake_driver([])
        with patch.object(pycubrid, "connect", return_value=driver) as connect:
            name = wrapper.creation._create_test_db(verbosity=0, autoclobber=False)
        self.assertEqual(name, "app_test")
        self.assertEqual(connect.call_args.kwargs["database"], "app_test")
        driver.close.assert_called_once_with()
        executed = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertFalse(any("DROP" in sql or "CREATE" in sql for sql in executed), executed)

    def test_non_empty_test_database_is_refused(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, _ = fake_driver(["orders"])
        with patch.object(pycubrid, "connect", return_value=driver):
            with self.assertRaisesRegex(ImproperlyConfigured, "not empty.*--keepdb"):
                wrapper.creation._create_test_db(verbosity=0, autoclobber=True)

    def test_keepdb_reuses_a_non_empty_test_database(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, _ = fake_driver(["orders"])
        with patch.object(pycubrid, "connect", return_value=driver):
            name = wrapper.creation._create_test_db(verbosity=0, autoclobber=False, keepdb=True)
        self.assertEqual(name, "app_test")

    def test_missing_test_database_explains_createdb(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        failure = pycubrid.OperationalError("database not found")
        with patch.object(pycubrid, "connect", side_effect=failure):
            with self.assertRaisesRegex(ImproperlyConfigured, "cubrid createdb"):
                wrapper.creation._create_test_db(verbosity=0, autoclobber=False)

    def test_parallel_cloning_is_not_supported(self):
        with self.assertRaisesRegex(NotImplementedError, "--parallel"):
            make_wrapper(TEST={"NAME": "app_test"}).creation._clone_test_db("1", 0)


class DestroyTests(TestCase):
    def prepared_wrapper(self):
        """A wrapper whose test database was prepared, as create_test_db() leaves it."""
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, _ = fake_driver([])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._create_test_db(verbosity=0, autoclobber=False)
        wrapper.settings_dict["NAME"] = "app_test"
        return wrapper

    def test_only_tables_django_created_are_dropped(self):
        wrapper = self.prepared_wrapper()
        driver, cursor = fake_driver(["django_migrations", "kept_by_user"], ["kept_by_user"])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._destroy_test_db("app_test", verbosity=0)
        executed = [call.args[0] for call in cursor.execute.call_args_list]
        drops = [sql for sql in executed if sql.startswith("DROP")]
        self.assertEqual(drops, ['DROP TABLE IF EXISTS "django_migrations" CASCADE CONSTRAINTS'])
        self.assertIsNone(wrapper.connection)

    def test_refuses_a_database_that_was_not_prepared(self):
        # destroy_test_db() passes the connection's current NAME, so a call made before
        # create_test_db() would otherwise point at the real database.
        wrapper = make_wrapper(NAME="production", TEST={"NAME": "app_test"})
        with patch.object(pycubrid, "connect") as connect:
            with self.assertRaisesRegex(ImproperlyConfigured, "Refusing to drop"):
                wrapper.creation.destroy_test_db(verbosity=0)
        connect.assert_not_called()

    def test_refuses_a_name_other_than_the_test_name(self):
        wrapper = self.prepared_wrapper()
        with patch.object(pycubrid, "connect") as connect:
            with self.assertRaisesRegex(ImproperlyConfigured, "Refusing to drop"):
                wrapper.creation._destroy_test_db("app", verbosity=0)
        connect.assert_not_called()

    def test_refuses_a_second_teardown(self):
        wrapper = self.prepared_wrapper()
        driver, _ = fake_driver([], [])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._destroy_test_db("app_test", verbosity=0)
        with patch.object(pycubrid, "connect") as connect:
            with self.assertRaisesRegex(ImproperlyConfigured, "Refusing to drop"):
                wrapper.creation._destroy_test_db("app_test", verbosity=0)
        connect.assert_not_called()
