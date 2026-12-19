"""Test cases that tests/live_test_runner.py runs through Django's test runner.

The module name doesn't start with "test", so the offline unittest and pytest runs
never import it.
"""

import os

from django.db import connection
from django.test import TestCase, TransactionTestCase

from django_pycubrid.creation import TEST_MARKER_TABLE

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
