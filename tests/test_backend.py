from unittest import TestCase
from unittest.mock import Mock

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

from django.db import NotSupportedError, connections

from django_pycubrid.base import Cursor, convert_placeholders


class BackendTests(TestCase):
    def test_engine_loads_without_connecting(self):
        db = connections["default"]
        self.assertEqual(db.vendor, "cubrid")
        self.assertEqual(db.get_connection_params()["database"], "sample")
        self.assertEqual(db.get_connection_params()["port"], 33000)
        self.assertIsNone(db.connection)

    def test_percent_escapes_and_placeholders(self):
        self.assertEqual(convert_placeholders("SELECT '%%s', %s"), "SELECT '%s', ?")

    def test_raw_sql_keeps_percent_without_parameters(self):
        driver = Mock()
        Cursor(driver).execute("SELECT '%'")
        driver.execute.assert_called_once_with("SELECT '%'")

    def test_bound_values_stay_separate_from_sql(self):
        driver = Mock()
        Cursor(driver).execute("SELECT %s", ("O'Reilly",))
        driver.execute.assert_called_once_with("SELECT ?", ("O'Reilly",))

    def test_named_parameters_fail_explicitly(self):
        driver = Mock()
        with self.assertRaises(NotSupportedError):
            Cursor(driver).execute("SELECT %(name)s", {"name": "x"})
        driver.execute.assert_not_called()
