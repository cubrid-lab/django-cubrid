"""Test database handling for ``manage.py test``.

CUBRID creates databases with the ``cubrid createdb`` utility on the server host and
rejects SQL ``CREATE DATABASE``. This backend therefore never creates or drops a
database. ``DATABASES[alias]["TEST"]["NAME"]`` must name an existing, empty CUBRID
database other than ``NAME``. The test runner migrates into it, and on teardown drops
only the tables that Django created there.
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError
from django.db.backends.base.creation import BaseDatabaseCreation


class DatabaseCreation(BaseDatabaseCreation):
    def _get_test_db_name(self) -> str:
        settings_dict = self.connection.settings_dict
        alias = self.connection.alias
        test_name: str | None = settings_dict["TEST"]["NAME"]
        if not test_name:
            raise ImproperlyConfigured(
                f"Set DATABASES[{alias!r}]['TEST']['NAME'] to an existing, empty CUBRID "
                "database. CUBRID can't create databases from SQL, so the test runner "
                "uses a database that you create with `cubrid createdb`."
            )
        if test_name == settings_dict["NAME"]:
            raise ImproperlyConfigured(
                f"DATABASES[{alias!r}]['TEST']['NAME'] must differ from NAME; the test "
                "runner drops the tables it creates there."
            )
        return test_name

    def _create_test_db(self, verbosity: int, autoclobber: bool, keepdb: bool = False) -> str:
        test_name = self._get_test_db_name()
        tables = self._existing_tables(test_name)
        if tables and not keepdb:
            shown = ", ".join(sorted(tables)[:5]) + (", ..." if len(tables) > 5 else "")
            raise ImproperlyConfigured(
                f"The test database {test_name!r} for alias {self.connection.alias!r} is "
                f"not empty ({len(tables)} tables: {shown}). Empty it, or run the tests "
                "with --keepdb to reuse it."
            )
        return test_name

    def _clone_test_db(self, suffix: str, verbosity: int, keepdb: bool = False) -> None:
        raise NotImplementedError(
            "CUBRID test databases can't be cloned; run the tests without --parallel."
        )

    def _destroy_test_db(self, test_database_name: str, verbosity: int) -> None:
        # destroy_test_db() has already pointed this connection at the test database.
        if self.connection.settings_dict["NAME"] != test_database_name:
            raise ImproperlyConfigured(
                f"Refusing to drop tables: the connection points at "
                f"{self.connection.settings_dict['NAME']!r}, not {test_database_name!r}."
            )
        introspection = self.connection.introspection
        with self.connection.cursor() as cursor:
            existing = set(introspection.table_names(cursor, include_views=True))
            created = set(introspection.django_table_names(include_views=True))
            created.add("django_migrations")
            created.update(_cache_tables())
            to_drop = sorted(existing & created)
            if to_drop:
                names = ", ".join(self.connection.ops.quote_name(name) for name in to_drop)
                cursor.execute(f"DROP TABLE IF EXISTS {names} CASCADE CONSTRAINTS")
            remaining = set(introspection.table_names(cursor, include_views=True))
        self.connection.close()
        if remaining and verbosity >= 1:
            self.log(
                f"Left {len(remaining)} tables in {test_database_name!r} that Django didn't "
                f"create ({', '.join(sorted(remaining))}); the next run needs an empty database."
            )

    def _existing_tables(self, database_name: str) -> list[str]:
        test_connection = self.connection.copy()
        test_connection.settings_dict["NAME"] = database_name
        try:
            with test_connection.cursor() as cursor:
                tables: list[str] = test_connection.introspection.table_names(
                    cursor, include_views=True
                )
                return tables
        except DatabaseError as exc:
            raise ImproperlyConfigured(
                f"Can't connect to the test database {database_name!r}. Create it on the "
                f"CUBRID server with `cubrid createdb` and start it first ({exc})."
            ) from exc
        finally:
            test_connection.close()


def _cache_tables() -> set[str]:
    """Tables that ``createcachetable`` makes for database caches."""
    return {
        cache["LOCATION"]
        for cache in settings.CACHES.values()
        if cache.get("BACKEND") == "django.core.cache.backends.db.DatabaseCache"
    }
