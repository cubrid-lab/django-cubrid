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
from django.test.utils import override_settings
from django.db.utils import ConnectionHandler

from django_pycubrid.base import DatabaseWrapper
from django_pycubrid.creation import TEST_MARKER_TABLE, DatabaseCreation

ALIAS = "creation"


def make_wrapper(**database):
    databases = ConnectionHandler().configure_settings(
        {
            "default": {"ENGINE": "django_pycubrid", "NAME": "sample"},
            ALIAS: {"ENGINE": "django_pycubrid", "NAME": "app", **database},
        }
    )
    return DatabaseWrapper(databases[ALIAS], alias=ALIAS)


def executed(cursor):
    return [call.args[0] for call in cursor.execute.call_args_list]


def changes(cursor):
    """Statements other than catalog reads."""
    return [sql for sql in executed(cursor) if not sql.lstrip().upper().startswith("SELECT")]


CREATE_MARKER = f'CREATE TABLE "{TEST_MARKER_TABLE}" (created_at DATETIME)'


RUNNER_MARKER = [("created_at", "INSTANCE", "DATETIME", "YES")]


def fake_driver(*table_lists, other_owners=(), marker_columns=RUNNER_MARKER, marker_rows=0):
    """A driver connection whose catalog queries return each list of tables in turn.

    A table is a name (a table) or a (name, class_type) pair. other_owners lists the
    (owner, name) pairs of other users' classes, which every database-wide query returns.
    marker_columns and marker_rows describe the marker table's columns and row count;
    by default they are those of the marker the runner creates.
    """
    lists = iter(table_lists)
    cursor = Mock(name="driver cursor")

    def fetchall():
        sql = cursor.execute.call_args.args[0]
        if "owner_name <> CURRENT_USER" in sql:
            return list(other_owners)
        if "FROM db_attribute" in sql:
            return list(marker_columns)
        return [(t, "CLASS") if isinstance(t, str) else t for t in next(lists)]

    def fetchone():
        sql = cursor.execute.call_args.args[0]
        if sql.startswith("SELECT COUNT(*)"):
            return (marker_rows,)
        raise AssertionError(f"Unexpected fetchone() after {sql!r}")

    cursor.fetchall.side_effect = fetchall
    cursor.fetchone.side_effect = fetchone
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
    def create(self, tables, keepdb=False):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, cursor = fake_driver(tables)
        with patch.object(pycubrid, "connect", return_value=driver) as connect:
            name = wrapper.creation._create_test_db(verbosity=0, autoclobber=False, keepdb=keepdb)
        self.assertEqual(name, "app_test")
        self.assertEqual(connect.call_args.kwargs["database"], "app_test")
        driver.close.assert_called_once_with()
        return wrapper, cursor

    def test_empty_test_database_is_used_and_marked(self):
        wrapper, cursor = self.create([])
        self.assertEqual(changes(cursor), [CREATE_MARKER])
        self.assertEqual(wrapper.creation._prepared_test_db, "app_test")

    def test_database_with_only_the_marker_is_used_as_is(self):
        _, cursor = self.create([TEST_MARKER_TABLE])
        self.assertEqual(changes(cursor), [])

    def test_non_empty_test_database_is_refused(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, cursor = fake_driver(["orders", TEST_MARKER_TABLE])
        with patch.object(pycubrid, "connect", return_value=driver):
            with self.assertRaisesRegex(ImproperlyConfigured, "not empty.*--keepdb"):
                wrapper.creation._create_test_db(verbosity=0, autoclobber=True)
        self.assertEqual(changes(cursor), [])
        self.assertIsNone(wrapper.creation._prepared_test_db)

    def test_keepdb_reuses_a_marked_test_database(self):
        _, cursor = self.create(["orders", TEST_MARKER_TABLE.upper()], keepdb=True)
        self.assertEqual(changes(cursor), [])

    def test_keepdb_marks_an_empty_test_database(self):
        _, cursor = self.create([], keepdb=True)
        self.assertEqual(changes(cursor), [CREATE_MARKER])

    def test_keepdb_refuses_a_non_empty_database_without_the_marker(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, cursor = fake_driver(["orders", "customers"])
        with patch.object(pycubrid, "connect", return_value=driver):
            with self.assertRaisesRegex(
                ImproperlyConfigured, f"Refusing to reuse 'app_test'.*no {TEST_MARKER_TABLE}"
            ):
                wrapper.creation._create_test_db(verbosity=0, autoclobber=False, keepdb=True)
        self.assertEqual(changes(cursor), [])
        self.assertIsNone(wrapper.creation._prepared_test_db)
        driver.close.assert_called_once_with()

    def test_another_owners_tables_make_the_database_non_empty(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        for keepdb, message in ((False, "not empty.*app.orders"), (True, "Refusing to reuse")):
            driver, cursor = fake_driver([], other_owners=[("APP", "orders")])
            with patch.object(pycubrid, "connect", return_value=driver):
                with self.assertRaisesRegex(ImproperlyConfigured, message):
                    wrapper.creation._create_test_db(verbosity=0, autoclobber=False, keepdb=keepdb)
            self.assertEqual(changes(cursor), [])
            self.assertIn("is_system_class = 'NO'", executed(cursor)[-1])
        self.assertIsNone(wrapper.creation._prepared_test_db)

    def test_keepdb_reuses_a_marked_database_with_another_owners_tables(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        driver, cursor = fake_driver([TEST_MARKER_TABLE], other_owners=[("APP", "orders")])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._create_test_db(verbosity=0, autoclobber=False, keepdb=True)
        self.assertEqual(changes(cursor), [])
        self.assertEqual(wrapper.creation._prepared_test_db, "app_test")

    def test_a_view_named_like_the_marker_is_refused(self):
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        for keepdb in (False, True):
            driver, cursor = fake_driver(["orders", (TEST_MARKER_TABLE, "VCLASS")])
            with patch.object(pycubrid, "connect", return_value=driver):
                with self.assertRaisesRegex(ImproperlyConfigured, "has a view named"):
                    wrapper.creation._create_test_db(verbosity=0, autoclobber=False, keepdb=keepdb)
            self.assertEqual(changes(cursor), [])
        self.assertIsNone(wrapper.creation._prepared_test_db)

    def test_marker_is_recognised_by_its_layout_and_rows(self):
        _, cursor = self.create([TEST_MARKER_TABLE])
        calls = cursor.execute.call_args_list
        (attributes,) = [call for call in calls if "FROM db_attribute" in call.args[0]]
        self.assertIn("owner_name = CURRENT_USER", attributes.args[0])
        self.assertEqual(list(attributes.args[1]), [TEST_MARKER_TABLE])
        self.assertIn(f'SELECT COUNT(*) FROM "{TEST_MARKER_TABLE}"', executed(cursor))

    def test_a_same_named_table_that_is_not_the_marker_is_refused(self):
        cases = {
            "another column": {"marker_columns": [("id", "INSTANCE", "INTEGER", "YES")]},
            "another type": {"marker_columns": [("created_at", "INSTANCE", "DATE", "YES")]},
            "not null": {"marker_columns": [("created_at", "INSTANCE", "DATETIME", "NO")]},
            "a class attribute": {"marker_columns": [("created_at", "CLASS", "DATETIME", "YES")]},
            "an extra column": {
                "marker_columns": RUNNER_MARKER + [("note", "INSTANCE", "STRING", "YES")]
            },
            "rows": {"marker_rows": 1},
        }
        wrapper = make_wrapper(TEST={"NAME": "app_test"})
        for case, marker in cases.items():
            for keepdb, tables in ((False, []), (True, []), (True, ["orders"])):
                with self.subTest(case, keepdb=keepdb, tables=tables):
                    driver, cursor = fake_driver([*tables, TEST_MARKER_TABLE], **marker)
                    with patch.object(pycubrid, "connect", return_value=driver):
                        with self.assertRaisesRegex(
                            ImproperlyConfigured,
                            f"has a table named {TEST_MARKER_TABLE} that the test runner "
                            "didn't create.*Check TEST NAME",
                        ):
                            wrapper.creation._create_test_db(
                                verbosity=0, autoclobber=False, keepdb=keepdb
                            )
                    self.assertEqual(changes(cursor), [])
                    driver.close.assert_called_once_with()
        self.assertIsNone(wrapper.creation._prepared_test_db)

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

    def test_only_tables_django_created_are_dropped_and_the_marker_kept(self):
        wrapper = self.prepared_wrapper()
        tables = ["django_migrations", "kept_by_user", TEST_MARKER_TABLE]
        driver, cursor = fake_driver(tables, ["kept_by_user", TEST_MARKER_TABLE])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._destroy_test_db("app_test", verbosity=0)
        self.assertEqual(
            changes(cursor), ['DROP TABLE IF EXISTS "django_migrations" CASCADE CONSTRAINTS']
        )
        self.assertIsNone(wrapper.connection)

    def test_marker_is_dropped_with_the_last_table(self):
        wrapper = self.prepared_wrapper()
        driver, cursor = fake_driver(["django_migrations", TEST_MARKER_TABLE], [])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._destroy_test_db("app_test", verbosity=0)
        self.assertEqual(
            changes(cursor),
            [
                f'DROP TABLE IF EXISTS "django_migrations", "{TEST_MARKER_TABLE}" '
                "CASCADE CONSTRAINTS"
            ],
        )

    def test_marker_is_kept_while_another_owners_tables_remain(self):
        wrapper = self.prepared_wrapper()
        driver, cursor = fake_driver(
            ["django_migrations", TEST_MARKER_TABLE],
            [TEST_MARKER_TABLE],
            other_owners=[("APP", "orders")],
        )
        with patch.object(pycubrid, "connect", return_value=driver):
            with patch.object(wrapper.creation, "log") as log:
                wrapper.creation._destroy_test_db("app_test", verbosity=1)
        self.assertEqual(
            changes(cursor), ['DROP TABLE IF EXISTS "django_migrations" CASCADE CONSTRAINTS']
        )
        self.assertIn("app.orders", log.call_args.args[0])

    def test_a_same_named_table_that_is_not_the_marker_is_never_dropped(self):
        for marker in (
            {"marker_columns": [("id", "INSTANCE", "INTEGER", "YES")]},
            {"marker_rows": 2},
        ):
            with self.subTest(**marker):
                wrapper = self.prepared_wrapper()
                driver, cursor = fake_driver(
                    ["django_migrations", TEST_MARKER_TABLE], [TEST_MARKER_TABLE], **marker
                )
                with patch.object(pycubrid, "connect", return_value=driver):
                    with patch.object(wrapper.creation, "log") as log:
                        wrapper.creation._destroy_test_db("app_test", verbosity=1)
                self.assertEqual(
                    changes(cursor),
                    ['DROP TABLE IF EXISTS "django_migrations" CASCADE CONSTRAINTS'],
                )
                message = log.call_args.args[0]
                self.assertIn("Left 1 tables in 'app_test'", message)
                self.assertIn(f"({TEST_MARKER_TABLE})", message)
                self.assertNotIn("--keepdb can reuse it", message)

    def test_a_cache_table_named_like_the_marker_is_dropped_only_as_the_marker(self):
        caches = {
            "default": {
                "BACKEND": "django.core.cache.backends.db.DatabaseCache",
                "LOCATION": TEST_MARKER_TABLE,
            }
        }
        for marker, dropped in (({}, True), ({"marker_rows": 1}, False)):
            with self.subTest(**marker), override_settings(CACHES=caches):
                wrapper = self.prepared_wrapper()
                tables = ["django_migrations", TEST_MARKER_TABLE]
                driver, cursor = fake_driver(tables, [TEST_MARKER_TABLE], **marker)
                with patch.object(pycubrid, "connect", return_value=driver):
                    wrapper.creation._destroy_test_db("app_test", verbosity=0)
                names = '"django_migrations"' + (f', "{TEST_MARKER_TABLE}"' if dropped else "")
                self.assertEqual(
                    changes(cursor), [f"DROP TABLE IF EXISTS {names} CASCADE CONSTRAINTS"]
                )

    def test_a_view_named_like_the_marker_is_never_dropped(self):
        wrapper = self.prepared_wrapper()
        view = (TEST_MARKER_TABLE, "VCLASS")
        driver, cursor = fake_driver(["django_migrations", view], [view])
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.creation._destroy_test_db("app_test", verbosity=0)
        self.assertEqual(
            changes(cursor), ['DROP TABLE IF EXISTS "django_migrations" CASCADE CONSTRAINTS']
        )
        self.assertFalse(any("db_attribute" in sql for sql in executed(cursor)))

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
