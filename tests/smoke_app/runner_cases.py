"""Test cases that tests/live_test_runner.py runs through Django's test runner.

The module name doesn't start with "test", so the offline unittest and pytest runs
never import it.
"""

import os

from django.db import connection
from django.test import TestCase, TransactionTestCase

from .models import Item


class TestDatabaseTests(TransactionTestCase):
    def test_runs_in_the_test_database(self):
        self.assertEqual(connection.settings_dict["NAME"], os.environ["CUBRID_TEST_DATABASE"])
        Item.objects.create(name="created in a test", count=1)
        self.assertEqual(Item.objects.count(), 1)

    def test_tables_are_flushed_between_tests(self):
        self.assertEqual(Item.objects.count(), 0)
        Item.objects.create(name="also created in a test", count=2)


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
