"""Validate the initial backend against a disposable, empty CUBRID database."""

import os

import django
from django.conf import settings
from django.core.management import call_command
from django.db import connection, transaction


def main():
    settings.configure(
        INSTALLED_APPS=["smoke_app"],
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
        TIME_ZONE="UTC",
        DATABASES={
            "default": {
                "ENGINE": "django_pycubrid",
                "NAME": os.environ["CUBRID_DATABASE"],
                "HOST": os.environ.get("CUBRID_HOST", "localhost"),
                "PORT": os.environ.get("CUBRID_PORT", "33000"),
                "USER": os.environ.get("CUBRID_USER", "dba"),
                "PASSWORD": os.environ["CUBRID_PASSWORD"],
            }
        },
    )
    django.setup()

    from smoke_app.models import ExistingItem, Item

    if connection.introspection.table_names():
        raise RuntimeError("The smoke test requires an empty, disposable database.")

    class RollBack(Exception):
        pass

    try:
        call_command("migrate", "smoke_app", interactive=False)

        item = Item.objects.create(name="O'Reilly", count=1)
        assert item.pk is not None
        assert Item.objects.get(pk=item.pk).name == "O'Reilly"
        Item.objects.filter(pk=item.pk).update(count=2)
        assert Item.objects.get(pk=item.pk).count == 2

        try:
            with transaction.atomic():
                Item.objects.create(name="rolled back", count=3)
                raise RollBack
        except RollBack:
            pass
        assert not Item.objects.filter(name="rolled back").exists()
        item.delete()
        assert not Item.objects.exists()

        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE TABLE django_pycubrid_existing "
                "(id BIGINT PRIMARY KEY, name VARCHAR(120) NOT NULL)"
            )
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO django_pycubrid_existing (id, name) VALUES (%s, %s)",
                    [1, "existing record"],
                )
            assert ExistingItem.objects.get(pk=1).name == "existing record"
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DROP TABLE django_pycubrid_existing")

        call_command("migrate", "smoke_app", "zero", interactive=False)
        assert Item._meta.db_table not in connection.introspection.table_names()
        print("PASS: CUBRID", ".".join(map(str, connection.get_database_version())))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
