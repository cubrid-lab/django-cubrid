"""SQL generated for duration and datetime arithmetic, checked without a database."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

from django.db import connections, models
from django.db.models import DurationField, ExpressionWrapper, F, Value

from django_pycubrid.operations import DurationSQL, TemporalSQL


class Trip(models.Model):
    start = models.DateTimeField()
    day = models.DateField()
    at = models.TimeField()
    length = models.DurationField()

    class Meta:
        app_label = "duration_sql"


def select_sql(queryset):
    sql, params = queryset.query.get_compiler(using="default").as_sql()
    return sql[len("SELECT ") : sql.index(" FROM ")], list(params)


def column(name):
    return f'"duration_sql_trip"."{name}"'


class CombineDurationExpressionTests(TestCase):
    def setUp(self):
        self.ops = connections["default"].ops

    def test_format_marks_the_duration_operand(self):
        sql = self.ops.format_for_duration_arithmetic('"t"."d"')
        self.assertIsInstance(sql, DurationSQL)
        self.assertEqual(sql, '"t"."d"')

    def test_datetime_plus_and_minus_duration_add_milliseconds(self):
        duration = DurationSQL('"t"."d"')
        for internal_type in ("DateTimeField", "DateField", None):
            with self.subTest(internal_type=internal_type):
                other = TemporalSQL('"t"."w"', internal_type)
                self.assertEqual(
                    self.ops.combine_duration_expression("+", [other, duration]),
                    'CAST("t"."w" AS DATETIME) + ("t"."d") DIV 1000',
                )
                self.assertEqual(
                    self.ops.combine_duration_expression("-", [other, duration]),
                    'CAST("t"."w" AS DATETIME) - ("t"."d") DIV 1000',
                )
        # Unmarked SQL (DurationExpression.as_sql() without this backend's compiler)
        # is treated as a DATETIME too.
        self.assertEqual(
            self.ops.combine_duration_expression("+", ["%s", duration]),
            'CAST(%s AS DATETIME) + ("t"."d") DIV 1000',
        )

    def test_duration_first_keeps_operand_order(self):
        self.assertEqual(
            self.ops.combine_duration_expression(
                "+", [DurationSQL("%s"), TemporalSQL("%s", "DateTimeField")]
            ),
            "(%s) DIV 1000 + CAST(%s AS DATETIME)",
        )

    def test_time_plus_duration_adds_seconds(self):
        self.assertEqual(
            self.ops.combine_duration_expression(
                "+", [TemporalSQL('"t"."a"', "TimeField"), DurationSQL('"t"."d"')]
            ),
            'CAST("t"."a" AS TIME) + ("t"."d") DIV 1000000',
        )

    def test_scaling_a_duration_is_plain_arithmetic(self):
        for connector in ("*", "/"):
            with self.subTest(connector=connector):
                self.assertEqual(
                    self.ops.combine_duration_expression(
                        connector, [DurationSQL('"t"."d"'), TemporalSQL("%s", "IntegerField")]
                    ),
                    f'"t"."d" {connector} %s',
                )

    def test_numeric_operand_is_not_cast(self):
        self.assertEqual(
            self.ops.combine_duration_expression(
                "+", [TemporalSQL('"t"."n"', "IntegerField"), DurationSQL('"t"."d"')]
            ),
            '"t"."n" + "t"."d"',
        )


class SubtractTemporalsTests(TestCase):
    def setUp(self):
        self.ops = connections["default"].ops

    def test_differences_are_microseconds(self):
        cases = {
            "DateTimeField": "((CAST(a AS DATETIME) - CAST(%s AS DATETIME)) * 1000)",
            "DateField": "((CAST(a AS DATE) - CAST(%s AS DATE)) * 86400000000)",
            "TimeField": "((CAST(a AS TIME) - CAST(%s AS TIME)) * 1000000)",
        }
        for internal_type, expected in cases.items():
            with self.subTest(internal_type=internal_type):
                self.assertEqual(
                    self.ops.subtract_temporals(internal_type, ("a", [1]), ("%s", (2,))),
                    (expected, (1, 2)),
                )

    def test_feature_flag(self):
        self.assertTrue(connections["default"].features.supports_temporal_subtraction)


class DurationQueryTests(TestCase):
    def test_compiler_marks_operand_types(self):
        sql, params = select_sql(
            Trip.objects.annotate(
                later=F("start") + F("length"),
                at_later=F("at") + timedelta(seconds=90),
                day_later=Value(timedelta(days=1)) + F("day"),
            ).values("later", "at_later", "day_later")
        )
        self.assertEqual(
            sql,
            f"(CAST({column('start')} AS DATETIME) + ({column('length')}) DIV 1000) AS"
            ' "later", '
            f"(CAST({column('at')} AS TIME) + (%s) DIV 1000000) AS"
            ' "at_later", '
            f'((%s) DIV 1000 + CAST({column("day")} AS DATETIME)) AS "day_later"',
        )
        self.assertEqual(params, [90_000_000, 86_400_000_000])

    def test_temporal_subtraction_and_scaling(self):
        sql, params = select_sql(
            Trip.objects.annotate(
                days=F("day") - Value(date(2024, 1, 1)),
                double=ExpressionWrapper(F("length") * 2, output_field=DurationField()),
            ).values("days", "double")
        )
        self.assertEqual(
            sql,
            f"((CAST({column('day')} AS DATE) - CAST(%s AS DATE)) * 86400000000) AS"
            f' "days", ({column("length")} * %s) AS "double"',
        )
        self.assertEqual(params, [date(2024, 1, 1), 2])

    def test_update_uses_the_backend_compiler(self):
        query = Trip.objects.all().query.chain(models.sql.UpdateQuery)
        query.add_update_values({"start": F("start") + timedelta(hours=1)})
        sql, params = query.get_compiler(using="default").as_sql()
        self.assertIn(f"CAST({column('start')} AS DATETIME) + (%s) DIV 1000", sql)
        self.assertEqual(list(params), [3_600_000_000])


class DurationConverterTests(TestCase):
    def test_converts_integers_and_decimals(self):
        connection = connections["default"]
        convert = connection.ops.convert_durationfield_value
        self.assertEqual(convert(1_500_000, None, connection), timedelta(seconds=1.5))
        self.assertEqual(convert(Decimal("2160000000.0"), None, connection), timedelta(minutes=36))
        self.assertIsNone(convert(None, None, connection))

    def test_large_decimals_keep_every_microsecond(self):
        connection = connections["default"]
        convert = connection.ops.convert_durationfield_value
        # 2**53 + 1 microseconds is not representable as a float.
        value = convert(Decimal("9007199254740993.0"), None, connection)
        self.assertEqual(value, timedelta(microseconds=9_007_199_254_740_993))
        # Fractions round half to even, as timedelta rounds a float.
        self.assertEqual(convert(Decimal("2.5"), None, connection), timedelta(microseconds=2))
        self.assertEqual(convert(Decimal("3.5"), None, connection), timedelta(microseconds=4))
        self.assertEqual(convert(Decimal("-1.4"), None, connection), timedelta(microseconds=-1))
        self.assertEqual(convert(1.5, None, connection), timedelta(microseconds=2))
