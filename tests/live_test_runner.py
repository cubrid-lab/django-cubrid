"""Run Django's test runner against CUBRID with a pre-created test database.

Needs two empty, disposable databases on the same server: CUBRID_DATABASE (NAME) and
CUBRID_TEST_DATABASE (TEST NAME). The main database must stay untouched and the test
database must be empty again at the end. Run this before tests/live_smoke.py, which
also needs an empty main database.
"""

import os
from uuid import uuid4

import django
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def main():
    main_name = os.environ["CUBRID_DATABASE"]
    test_name = os.environ["CUBRID_TEST_DATABASE"]
    settings.configure(
        INSTALLED_APPS=["smoke_app"],
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
        TIME_ZONE="UTC",
        DATABASES={
            "default": {
                "ENGINE": "django_pycubrid",
                "NAME": main_name,
                "HOST": os.environ.get("CUBRID_HOST", "localhost"),
                "PORT": os.environ.get("CUBRID_PORT", "33000"),
                "USER": "dba",
                "PASSWORD": os.environ["CUBRID_PASSWORD"],
                "TEST": {"NAME": test_name},
            }
        },
    )
    django.setup()

    from django.db import connection
    from django.test.runner import DiscoverRunner

    from django_pycubrid.creation import TEST_MARKER_DDL, TEST_MARKER_TABLE

    def tables(name):
        copy = connection.copy()
        copy.settings_dict["NAME"] = name
        try:
            return set(copy.introspection.table_names())
        finally:
            copy.close()

    def run(keepdb):
        runner = DiscoverRunner(verbosity=1, keepdb=keepdb, interactive=False)
        try:
            return runner.run_tests(["smoke_app.runner_cases"])
        except ImproperlyConfigured:
            # A refused database setup leaves the test environment set up.
            runner.teardown_test_environment()
            raise

    def execute(name, sql):
        copy = connection.copy()
        copy.settings_dict["NAME"] = name
        try:
            with copy.cursor() as cursor:
                cursor.execute(sql)
        finally:
            copy.close()

    def rows(name, table):
        copy = connection.copy()
        copy.settings_dict["NAME"] = name
        try:
            with copy.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                return cursor.fetchone()[0]
        finally:
            copy.close()

    def refused(keepdb, text):
        try:
            run(keepdb=keepdb)
        except ImproperlyConfigured as exc:
            assert text in str(exc), exc
        else:
            raise AssertionError(f"The test database was accepted (keepdb={keepdb}).")

    main_before = tables(main_name)
    assert not tables(test_name), "The test database must start empty."

    # Another owner's table makes the database non-empty, although introspection (as
    # DBA) lists only the connected user's tables; nothing is marked or migrated.
    owner = f"django_other_{uuid4().hex[:8]}"
    execute(test_name, f"CREATE USER {owner}")
    try:
        execute(test_name, f"CREATE TABLE {owner}.orders (id INT)")
        refused(False, f"{owner}.orders")
        refused(True, TEST_MARKER_TABLE)
        assert not tables(test_name), tables(test_name)
    finally:
        execute(test_name, f"DROP TABLE IF EXISTS {owner}.orders")
        execute(test_name, f"DROP USER {owner}")

    # A view named like the marker isn't the marker.
    execute(test_name, f"CREATE VIEW {TEST_MARKER_TABLE} AS SELECT 1 AS one FROM db_root")
    try:
        refused(True, "has a view named")
    finally:
        execute(test_name, f"DROP VIEW {TEST_MARKER_TABLE}")
    assert not tables(test_name), tables(test_name)

    # Nor is a table with the marker's name but another layout, or the marker's layout
    # with rows: the runner refuses the database with or without --keepdb and leaves the
    # table and its rows alone.
    for ddl, insert in (
        (f"CREATE TABLE {TEST_MARKER_TABLE} (id INT)", "INSERT INTO {} VALUES (1)"),
        (TEST_MARKER_DDL, "INSERT INTO {} VALUES (SYS_DATETIME)"),
    ):
        execute(test_name, ddl)
        try:
            execute(test_name, insert.format(TEST_MARKER_TABLE))
            for keepdb in (False, True):
                refused(keepdb, "that the test runner didn't create")
            assert tables(test_name) == {TEST_MARKER_TABLE}, tables(test_name)
            assert rows(test_name, TEST_MARKER_TABLE) == 1
        finally:
            execute(test_name, f"DROP TABLE {TEST_MARKER_TABLE}")
    assert not tables(test_name), tables(test_name)

    # A normal run marks and migrates into the test database (runner_cases checks the
    # marker during the run) and empties it again afterwards, marker included.
    assert run(keepdb=False) == 0
    assert tables(test_name) == set(), tables(test_name)

    # --keepdb leaves the tables and the marker in place, and a second --keepdb run
    # reuses them.
    assert run(keepdb=True) == 0
    kept = tables(test_name)
    assert {"django_migrations", "smoke_app_item", TEST_MARKER_TABLE} <= kept, kept
    assert run(keepdb=True) == 0
    assert tables(test_name) == kept

    # --keepdb refuses a non-empty database without the marker before changing it.
    execute(test_name, f"DROP TABLE {TEST_MARKER_TABLE}")
    unmarked = tables(test_name)
    try:
        run(keepdb=True)
    except ImproperlyConfigured as exc:
        assert TEST_MARKER_TABLE in str(exc), exc
    else:
        raise AssertionError("--keepdb reused a non-empty database without the marker.")
    assert tables(test_name) == unmarked, tables(test_name)
    # A marker made by hand, as the README shows, is the runner's marker.
    execute(test_name, TEST_MARKER_DDL)
    assert tables(test_name) == kept
    assert run(keepdb=True) == 0
    assert tables(test_name) == kept

    # Without --keepdb, a non-empty test database is refused before anything runs.
    try:
        run(keepdb=False)
    except ImproperlyConfigured as exc:
        assert "not empty" in str(exc), exc
    else:
        raise AssertionError("A non-empty test database was accepted without --keepdb.")
    assert tables(test_name) == kept

    # Teardown never drops a table that only has the marker's name: swap the marker for
    # such a table, and teardown drops Django's tables but keeps it with its row.
    execute(test_name, f"DROP TABLE {TEST_MARKER_TABLE}")
    execute(test_name, f"CREATE TABLE {TEST_MARKER_TABLE} (note VARCHAR(20))")
    execute(test_name, f"INSERT INTO {TEST_MARKER_TABLE} VALUES ('user data')")
    connection.settings_dict["NAME"] = test_name
    connection.creation._destroy_test_db(test_name, verbosity=0)
    connection.settings_dict["NAME"] = main_name
    assert tables(test_name) == {TEST_MARKER_TABLE}, tables(test_name)
    assert rows(test_name, TEST_MARKER_TABLE) == 1
    execute(test_name, f"DROP TABLE {TEST_MARKER_TABLE}")
    assert tables(test_name) == set(), tables(test_name)

    assert tables(main_name) == main_before, "The main database changed."
    print("PASS: manage.py test lifecycle on", test_name)


if __name__ == "__main__":
    main()
