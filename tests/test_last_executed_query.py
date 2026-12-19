"""last_executed_query() renders parameters as CUBRID literals, checked offline."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock
from uuid import UUID

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

from django.db import connections

from django_pycubrid.base import Cursor
from django_pycubrid.operations import sql_literal


def last_query(sql, params):
    return connections["default"].ops.last_executed_query(None, sql, params)


class SqlLiteralTests(TestCase):
    def test_literals(self):
        cases = [
            (None, "NULL"),
            (True, "1"),
            (False, "0"),
            (42, "42"),
            (-7, "-7"),
            (1.5, "1.5"),
            (1e20, "1e+20"),
            (Decimal("12.3400"), "12.3400"),
            (Decimal("1E+3"), "1000"),
            # Pycubrid's forms: negative zero keeps its sign, a subnormal is an exact
            # product of normal doubles (CUBRID rejects subnormal literals).
            (0.0, "0.0"),
            (-0.0, "-0.0e0"),
            (5e-324, "(2.0501330894674953e-143 * 2.409919865102884e-181)"),
            (-5e-324, "(-2.0501330894674953e-143 * 2.409919865102884e-181)"),
            # Too many digits for a NUMERIC literal: shown compactly, never expanded.
            (Decimal("1E+1000000000"), "1E+1000000000"),
            (Decimal("1E-40"), "1E-40"),
            (Decimal("NaN"), "NaN"),
            ("plain", "'plain'"),
            ("O'Reilly", "'O''Reilly'"),
            # Backslashes are ordinary characters in CUBRID literals by default.
            ("back\\slash \\'", "'back\\slash \\'''"),
            ("100% _", "'100% _'"),
            (b"\x00A\xff", "X'0041ff'"),
            (bytearray(b"ab"), "X'6162'"),
            (memoryview(b"ab"), "X'6162'"),
            (datetime(2024, 1, 2, 3, 4, 5, 678901), "DATETIME'2024-01-02 03:04:05.678'"),
            (datetime(999, 1, 2), "DATETIME'0999-01-02 00:00:00.000'"),
            (
                datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=9))),
                "DATETIMETZ'2024-01-02 03:04:05.000 +09:00'",
            ),
            (
                datetime(2024, 1, 2, tzinfo=timezone(-timedelta(hours=3, minutes=30))),
                "DATETIMETZ'2024-01-02 00:00:00.000 -03:30'",
            ),
            (date(2024, 2, 29), "DATE'2024-02-29'"),
            (date(5, 6, 7), "DATE'0005-06-07'"),
            (time(23, 59, 1, 500000), "TIME'23:59:01'"),
            (UUID(int=1), "'00000000-0000-0000-0000-000000000001'"),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(sql_literal(value), expected)


class LastExecutedQueryTests(TestCase):
    def test_parameters_are_interpolated(self):
        sql = 'SELECT "t"."a" FROM "t" WHERE "t"."b" = %s AND "t"."c" IN (%s, %s)'
        self.assertEqual(
            last_query(sql, ["it's", 1, None]),
            'SELECT "t"."a" FROM "t" WHERE "t"."b" = \'it\'\'s\' AND "t"."c" IN (1, NULL)',
        )
        self.assertEqual(last_query("SELECT %s > %s", (2, 1)), "SELECT 2 > 1")

    def test_negative_number_after_a_minus_sign(self):
        # "2--1" would start a line comment; pycubrid inserts a space there too.
        self.assertEqual(last_query("SELECT 2-%s FROM db_root", [-1]), "SELECT 2- -1 FROM db_root")
        self.assertEqual(last_query("SELECT 2-%s", [-0.0]), "SELECT 2- -0.0e0")
        self.assertEqual(last_query("SELECT 2-%s", [1]), "SELECT 2-1")
        self.assertEqual(last_query("SELECT 2 - %s", [-1]), "SELECT 2 - -1")
        self.assertEqual(last_query("SELECT %s-%s", [-1, -2]), "SELECT -1- -2")

    def test_escaped_percent_signs(self):
        sql = "SELECT * FROM t WHERE a LIKE '100%%' AND b = %s"
        self.assertEqual(last_query(sql, ["x"]), "SELECT * FROM t WHERE a LIKE '100%' AND b = 'x'")
        self.assertEqual(last_query("SELECT '%%'", []), "SELECT '%'")

    def test_a_value_that_looks_like_a_placeholder_is_not_expanded(self):
        self.assertEqual(last_query("SELECT %s, %s", ["%s", "%%"]), "SELECT '%s', '%%'")

    def test_sql_without_parameters_is_unchanged(self):
        # Executed as is, without placeholder conversion, so a lone % stays.
        self.assertEqual(last_query("SELECT '100%'", None), "SELECT '100%'")

    def test_falls_back_to_the_base_form(self):
        # executemany() passes a list of parameter lists.
        self.assertTrue(last_query("INSERT INTO t VALUES (%s)", [[1], [2]]).startswith("QUERY = "))
        # The placeholders don't match the parameters.
        self.assertTrue(last_query("SELECT %s, %s", [1]).startswith("QUERY = "))


class ExecutedStatementTests(TestCase):
    """The statement the cursor executed is reported, not the one Django started with.

    Django captures the SQL for connection.queries before execute wrappers run, as
    the upstream test backends.base.test_base.ExecuteWrapperTests.test_wrapper_debug
    checks.
    """

    def setUp(self):
        self.ops = connections["default"].ops

    def test_reports_the_statement_the_cursor_executed(self):
        cursor = Cursor(Mock())
        cursor.execute("/* My comment */ SELECT %s", [1])
        self.assertEqual(
            self.ops.last_executed_query(cursor, "SELECT %s", [1]), "/* My comment */ SELECT 1"
        )
        cursor.execute("SELECT '100%'")
        self.assertEqual(self.ops.last_executed_query(cursor, "SELECT 2", None), "SELECT '100%'")

    def test_without_an_executed_statement_the_arguments_are_used(self):
        cursor = Cursor(Mock())
        self.assertEqual(self.ops.last_executed_query(cursor, "SELECT %s", [2]), "SELECT 2")

    def test_a_statement_is_reported_once(self):
        # A wrapper can stop a later execute() before it reaches the cursor; Django
        # still reports that call, which must not show the earlier statement.
        cursor = Cursor(Mock())
        cursor.execute("SELECT %s", [1])
        self.assertEqual(self.ops.last_executed_query(cursor, "SELECT %s", [1]), "SELECT 1")
        self.assertEqual(self.ops.last_executed_query(cursor, "SELECT %s", [2]), "SELECT 2")

    def test_parameters_changed_after_execute_are_not_reported(self):
        cursor = Cursor(Mock())
        params = [1]
        cursor.execute("SELECT %s", params)
        params[0] = 2
        self.assertEqual(self.ops.last_executed_query(cursor, "SELECT %s", params), "SELECT 1")
