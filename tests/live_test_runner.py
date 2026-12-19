"""Run Django's test runner against CUBRID with a pre-created test database.

Needs two empty, disposable databases on the same server: CUBRID_DATABASE (NAME) and
CUBRID_TEST_DATABASE (TEST NAME). The main database must stay untouched and the test
database must be empty again at the end. Run this before tests/live_smoke.py, which
also needs an empty main database.
"""

import os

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

    def tables(name):
        copy = connection.copy()
        copy.settings_dict["NAME"] = name
        try:
            return set(copy.introspection.table_names())
        finally:
            copy.close()

    def run(keepdb):
        runner = DiscoverRunner(verbosity=1, keepdb=keepdb, interactive=False)
        return runner.run_tests(["smoke_app.runner_cases"])

    main_before = tables(main_name)
    assert not tables(test_name), "The test database must start empty."

    # A normal run migrates into the test database and empties it again afterwards.
    assert run(keepdb=False) == 0
    assert tables(test_name) == set(), tables(test_name)

    # --keepdb leaves the tables in place, and a second --keepdb run reuses them.
    assert run(keepdb=True) == 0
    kept = tables(test_name)
    assert {"django_migrations", "smoke_app_item"} <= kept, kept
    assert run(keepdb=True) == 0

    # Without --keepdb, a non-empty test database is refused before anything runs.
    try:
        run(keepdb=False)
    except ImproperlyConfigured as exc:
        assert "not empty" in str(exc), exc
    else:
        raise AssertionError("A non-empty test database was accepted without --keepdb.")
    assert tables(test_name) == kept

    # Clean up the kept tables the way the test runner does.
    connection.settings_dict["NAME"] = test_name
    connection.creation._destroy_test_db(test_name, verbosity=0)
    connection.settings_dict["NAME"] = main_name
    assert tables(test_name) == set(), tables(test_name)

    assert tables(main_name) == main_before, "The main database changed."
    print("PASS: manage.py test lifecycle on", test_name)


if __name__ == "__main__":
    main()
