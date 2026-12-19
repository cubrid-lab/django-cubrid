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

from django_pycubrid.base import Cursor, CursorDebugWrapper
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
    """The debug log shows the statement the cursor ran, after execute wrappers.

    Django captures the SQL for connection.queries before execute wrappers run, as
    the upstream test backends.base.test_base.ExecuteWrapperTests.test_wrapper_debug
    checks.
    """

    def setUp(self):
        self.db = connections["default"]
        self.db.queries_log.clear()
        self.driver = Mock()
        self.cursor = self.db.make_debug_cursor(Cursor(self.driver))

    def logged(self):
        return self.db.queries_log[-1]["sql"]

    def test_the_debug_cursor_is_the_backends(self):
        self.assertIsInstance(self.cursor, CursorDebugWrapper)

    def test_logs_the_statement_a_wrapper_changed(self):
        def comment(execute, sql, params, many, context):
            return execute(f"/* My comment */ {sql}", [*params, 2], many, context)

        with self.db.execute_wrapper(comment):
            self.cursor.execute("SELECT %s, %s", [1])
        self.driver.execute.assert_called_once_with("/* My comment */ SELECT ?, ?", [1, 2])
        self.assertEqual(self.logged(), "/* My comment */ SELECT 1, 2")
        self.cursor.execute("SELECT '100%'")
        self.assertEqual(self.logged(), "SELECT '100%'")

    def test_a_call_that_never_reached_the_cursor_logs_its_own_sql(self):
        class Blocked(Exception):
            pass

        def block(execute, sql, params, many, context):
            raise Blocked

        self.cursor.execute("SELECT %s", [1])
        with self.db.execute_wrapper(block), self.assertRaises(Blocked):
            self.cursor.execute("SELECT %s", [2])
        self.assertEqual(self.logged(), "SELECT 2")

    def test_a_nested_call_does_not_replace_the_outer_statement(self):
        class Blocked(Exception):
            pass

        def nested_then_block(execute, sql, params, many, context):
            if sql == "SELECT 2":
                context["cursor"].execute("SELECT 1")
                raise Blocked
            return execute(sql, params, many, context)

        def nested_after_running(execute, sql, params, many, context):
            if sql == "SELECT 4":
                result = execute(sql, params, many, context)
                context["cursor"].execute("SELECT 5")
                return result
            return execute(sql, params, many, context)

        with self.db.execute_wrapper(nested_then_block), self.assertRaises(Blocked):
            self.cursor.execute("SELECT 2")
        self.assertEqual([q["sql"] for q in self.db.queries_log], ["SELECT 1", "SELECT 2"])
        self.db.queries_log.clear()
        with self.db.execute_wrapper(nested_after_running):
            self.cursor.execute("SELECT 4")
        self.assertEqual([q["sql"] for q in self.db.queries_log], ["SELECT 5", "SELECT 4"])

    def test_parameters_changed_after_execute_are_not_logged(self):
        def mutate(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            params[0][:] = b"b"
            return result

        with self.db.execute_wrapper(mutate):
            self.cursor.execute("SELECT %s", [bytearray(b"a")])
        self.assertEqual(self.logged(), "SELECT X'61'")

    def test_reading_the_statement_leaves_it_in_place(self):
        self.cursor.execute("SELECT %s", [1])
        ops = self.db.ops
        self.assertEqual(ops.last_executed_query(self.cursor.cursor, "SELECT 9", None), "SELECT 1")
        self.assertEqual(ops.last_executed_query(self.cursor.cursor, "SELECT 9", None), "SELECT 1")

    def test_a_batch_is_not_described_by_the_previous_statement(self):
        class Blocked(Exception):
            pass

        def block(execute, sql, params, many, context):
            raise Blocked

        def render():
            return self.db.ops.last_executed_query(
                self.cursor.cursor, "INSERT INTO t VALUES (%s)", [[1], [2]]
            )

        self.cursor.execute("SELECT %s", [1])
        self.cursor.executemany("INSERT INTO t VALUES (%s)", [[1], [2]])
        self.assertTrue(render().startswith("QUERY = 'INSERT INTO t"), render())
        self.cursor.execute("SELECT %s", [1])
        with self.db.execute_wrapper(block), self.assertRaises(Blocked):
            self.cursor.executemany("INSERT INTO t VALUES (%s)", [[1], [2]])
        self.assertTrue(render().startswith("QUERY = 'INSERT INTO t"), render())

    def test_a_nested_batch_keeps_the_outer_statement(self):
        def batch_after_running(execute, sql, params, many, context):
            if not many and sql.startswith("SELECT"):
                result = execute(f"/* rewritten */ {sql}", params, many, context)
                context["cursor"].executemany("INSERT INTO t VALUES (%s)", [[1]])
                return result
            return execute(sql, params, many, context)

        with self.db.execute_wrapper(batch_after_running):
            self.cursor.execute("SELECT %s", [3])
        self.assertEqual(self.logged(), "/* rewritten */ SELECT 3")

    def test_without_the_debug_cursor_the_arguments_are_rendered(self):
        cursor = Cursor(Mock())
        cursor.execute("SELECT %s", [1])
        self.assertEqual(self.db.ops.last_executed_query(cursor, "SELECT %s", [2]), "SELECT 2")
