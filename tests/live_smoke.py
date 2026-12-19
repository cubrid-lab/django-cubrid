"""Validate the initial backend against a disposable, empty CUBRID database."""

import os
from uuid import uuid4

import django
from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError, connection, connections, transaction


def check_lookups(Item):
    """Pattern, regex and comparison lookups against rows that contain wildcards."""
    from django.db.models import CharField, Value

    names = ["Apple", "apple pie", "Banana", "100% sure", "snake_case", "back\\slash", "Ünïcode"]
    Item.objects.bulk_create(Item(name=name, count=index) for index, name in enumerate(names))

    def matches(**lookup):
        return set(Item.objects.filter(**lookup).values_list("name", flat=True))

    def pattern(text):
        return Value(text, output_field=CharField())

    expected = [
        ({"name__exact": "Apple"}, {"Apple"}),
        ({"name__iexact": "APPLE"}, {"Apple"}),
        ({"name__iexact": "a_ple"}, set()),
        ({"name__contains": "pp"}, {"Apple", "apple pie"}),
        ({"name__contains": "%"}, {"100% sure"}),
        ({"name__contains": "_"}, {"snake_case"}),
        ({"name__contains": "\\"}, {"back\\slash"}),
        ({"name__icontains": "APP"}, {"Apple", "apple pie"}),
        ({"name__startswith": "a"}, {"apple pie"}),
        ({"name__istartswith": "A"}, {"Apple", "apple pie"}),
        ({"name__endswith": "e"}, {"Apple", "apple pie", "100% sure", "snake_case", "Ünïcode"}),
        ({"name__iendswith": "NA"}, {"Banana"}),
        # CUBRID's UPPER() folds ASCII letters only with the default collation, so
        # case-insensitive matching of other letters is a documented limitation.
        ({"name__iexact": "ÜNÏCODE"}, set()),
        ({"name__iexact": "ÜnïCODE"}, {"Ünïcode"}),
        ({"name__regex": "^[A-Z]"}, {"Apple", "Banana"}),
        ({"name__iregex": "^a"}, {"Apple", "apple pie"}),
        ({"name__contains": pattern("_")}, {"snake_case"}),
        ({"name__icontains": pattern("E_C")}, {"snake_case"}),
        ({"name__startswith": pattern("100%")}, {"100% sure"}),
        ({"name__endswith": pattern("Pie")}, set()),
        ({"name__iendswith": pattern("Pie")}, {"apple pie"}),
        ({"count__gt": 4}, {"back\\slash", "Ünïcode"}),
        ({"count__gte": 5}, {"back\\slash", "Ünïcode"}),
        ({"count__lt": 1}, {"Apple"}),
        ({"count__lte": 1}, {"Apple", "apple pie"}),
        ({"count__in": [2, 3]}, {"Banana", "100% sure"}),
    ]
    for lookup, names_expected in expected:
        found = matches(**lookup)
        assert found == names_expected, (lookup, found, names_expected)
    Item.objects.all().delete()


def main():
    reader = f"django_reader_{uuid4().hex[:8]}"
    database = {
        "ENGINE": "django_pycubrid",
        "NAME": os.environ["CUBRID_DATABASE"],
        "HOST": os.environ.get("CUBRID_HOST", "localhost"),
        "PORT": os.environ.get("CUBRID_PORT", "33000"),
        "USER": "dba",
        "PASSWORD": os.environ["CUBRID_PASSWORD"],
    }
    settings.configure(
        INSTALLED_APPS=["smoke_app"],
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
        TIME_ZONE="UTC",
        DATABASES={
            "default": database,
            "reader": {**database, "USER": reader, "PASSWORD": ""},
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

        with transaction.atomic():
            Item.objects.create(name="committed", count=3)
        try:
            with transaction.atomic():
                Item.objects.create(name="rolled back", count=4)
                raise RollBack
        except RollBack:
            pass
        # A new connection sees only what was committed.
        connection.close()
        assert Item.objects.filter(name="committed").exists()
        assert not Item.objects.filter(name="rolled back").exists()
        Item.objects.filter(name="committed").delete()
        item.delete()
        assert not Item.objects.exists()

        check_lookups(Item)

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
                cursor.execute(f"CREATE USER {reader}")
            try:
                with connection.cursor() as cursor:
                    cursor.execute(f"GRANT SELECT ON django_pycubrid_existing TO {reader}")
                    cursor.execute(
                        f"CREATE SYNONYM {reader}.django_pycubrid_existing "
                        "FOR dba.django_pycubrid_existing"
                    )
                try:
                    read_only_items = ExistingItem.objects.using("reader")
                    assert read_only_items.get(pk=1).name == "existing record"
                    try:
                        read_only_items.filter(pk=1).update(name="unexpected change")
                    except DatabaseError as exc:
                        if "update is not authorized" not in str(exc).lower():
                            raise
                    else:
                        raise AssertionError(
                            "The reader could update a table with only SELECT granted."
                        )
                    assert ExistingItem.objects.get(pk=1).name == "existing record"
                finally:
                    connections["reader"].close()
                    with connection.cursor() as cursor:
                        cursor.execute(f"DROP SYNONYM {reader}.django_pycubrid_existing")
            finally:
                with connection.cursor() as cursor:
                    cursor.execute(f"DROP USER {reader}")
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
