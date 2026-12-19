"""Test cases that tests/live_test_runner.py runs through Django's test runner.

The module name doesn't start with "test", so the offline unittest and pytest runs
never import it.
"""

import os

from django.db import connection
from django.test import TestCase, TransactionTestCase

from django_pycubrid.creation import TEST_MARKER_TABLE, _is_runner_marker

from .models import Book, Category, Item, Writer


class TestDatabaseTests(TransactionTestCase):
    def test_runs_in_the_test_database(self):
        self.assertEqual(connection.settings_dict["NAME"], os.environ["CUBRID_TEST_DATABASE"])
        Item.objects.create(name="created in a test", count=1)
        self.assertEqual(Item.objects.count(), 1)

    def test_tables_are_flushed_between_tests(self):
        self.assertEqual(Item.objects.count(), 0)
        Item.objects.create(name="also created in a test", count=2)

    def test_the_test_database_is_marked(self):
        self.assertIn(TEST_MARKER_TABLE, connection.introspection.table_names())
        with connection.cursor() as cursor:
            self.assertTrue(_is_runner_marker(cursor, connection.ops.quote_name))


class RelatedRowsFlushTests(TransactionTestCase):
    """The flush after each test empties tables that reference each other."""

    def test_1_creates_related_rows(self):
        author = Writer.objects.create(name="Flush", email="flush@example.com")
        Book.objects.create(headline="Flushed", author=author, editor=author)
        parent = Category.objects.create(name="parent")
        Category.objects.create(name="child", parent=parent)

    def test_2_tables_are_empty(self):
        for model in (Writer, Book, Category):
            self.assertFalse(model.objects.exists(), model)


class CascadeFlushTests(TransactionTestCase):
    """With available_apps, the flush also empties tables outside the apps that hold
    rows referencing the apps' tables (allow_cascade), here two raw tables in a chain."""

    available_apps = ["smoke_app"]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE TABLE runner_cascade_note (id INT PRIMARY KEY, writer_id BIGINT "
                f"NOT NULL REFERENCES {Writer._meta.db_table} (id))"
            )
            cursor.execute(
                "CREATE TABLE runner_cascade_tag (id INT PRIMARY KEY, note_id INT "
                "NOT NULL REFERENCES runner_cascade_note (id))"
            )

    @classmethod
    def tearDownClass(cls):
        with connection.cursor() as cursor:
            cursor.execute("DROP TABLE IF EXISTS runner_cascade_tag, runner_cascade_note")
        super().tearDownClass()

    def test_1_creates_referencing_rows(self):
        writer = Writer.objects.create(name="Cascade", email="cascade@example.com")
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO runner_cascade_note VALUES (1, %s)", [writer.pk])
            cursor.execute("INSERT INTO runner_cascade_tag VALUES (1, 1)")

    def test_2_referencing_tables_are_empty(self):
        self.assertFalse(Writer.objects.exists())
        with connection.cursor() as cursor:
            for table in ("runner_cascade_note", "runner_cascade_tag"):
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                self.assertEqual(cursor.fetchone(), (0,), table)


class RolledBackTests(TestCase):
    """TestCase wraps each test in a savepoint inside a class-wide transaction."""

    @classmethod
    def setUpTestData(cls):
        Item.objects.create(name="class data", count=0)

    def test_first_change_is_rolled_back(self):
        Item.objects.create(name="first test", count=1)
        self.assertEqual(Item.objects.count(), 2)

    def test_second_test_sees_only_class_data(self):
        self.assertEqual(list(Item.objects.values_list("name", flat=True)), ["class data"])
