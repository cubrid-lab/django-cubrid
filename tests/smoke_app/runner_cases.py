"""Test cases that tests/live_test_runner.py runs through Django's test runner.

The module name doesn't start with "test", so the offline unittest and pytest runs
never import it.
"""

import os

from django.db import connection
from django.test import TransactionTestCase

from .models import Item


class TestDatabaseTests(TransactionTestCase):
    def test_runs_in_the_test_database(self):
        self.assertEqual(connection.settings_dict["NAME"], os.environ["CUBRID_TEST_DATABASE"])
        Item.objects.create(name="created in a test", count=1)
        self.assertEqual(Item.objects.count(), 1)

    def test_tables_are_flushed_between_tests(self):
        self.assertEqual(Item.objects.count(), 0)
        Item.objects.create(name="also created in a test", count=2)
