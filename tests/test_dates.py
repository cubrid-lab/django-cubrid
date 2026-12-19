"""SQL generated for date and time extraction and truncation, checked without a database."""

from unittest import TestCase

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

from django.db import connections

COL = '"t"."c"'
THURSDAY = f"ADDDATE({COL}, 3 - WEEKDAY({COL}))"


class ExtractSqlTests(TestCase):
    def setUp(self):
        self.ops = connections["default"].ops

    def test_date_extract_sql(self):
        cases = {
            "year": (f"EXTRACT(YEAR FROM {COL})", ("p",)),
            "month": (f"EXTRACT(MONTH FROM {COL})", ("p",)),
            "day": (f"EXTRACT(DAY FROM {COL})", ("p",)),
            "hour": (f"EXTRACT(HOUR FROM {COL})", ("p",)),
            "minute": (f"EXTRACT(MINUTE FROM {COL})", ("p",)),
            "second": (f"EXTRACT(SECOND FROM {COL})", ("p",)),
            "quarter": (f"QUARTER({COL})", ("p",)),
            "week_day": (f"DAYOFWEEK({COL})", ("p",)),
            "iso_week_day": (f"WEEKDAY({COL}) + 1", ("p",)),
            "week": (f"(DAYOFYEAR({THURSDAY}) - 1) DIV 7 + 1", ("p", "p")),
            "iso_year": (f"YEAR({THURSDAY})", ("p", "p")),
        }
        for lookup, expected in cases.items():
            with self.subTest(lookup=lookup):
                self.assertEqual(self.ops.date_extract_sql(lookup, COL, ("p",)), expected)

    def test_time_extract_uses_extract(self):
        self.assertEqual(
            self.ops.time_extract_sql("hour", COL, ()), (f"EXTRACT(HOUR FROM {COL})", ())
        )

    def test_unknown_lookup_is_rejected(self):
        for method, args in (
            (self.ops.date_extract_sql, ("fortnight", COL, ())),
            (self.ops.date_trunc_sql, ("fortnight", COL, ())),
            (self.ops.datetime_trunc_sql, ("fortnight", COL, (), None)),
            (self.ops.time_trunc_sql, ("day", COL, ())),
        ):
            with self.subTest(method=method.__name__):
                with self.assertRaises(ValueError):
                    method(*args)


class TruncSqlTests(TestCase):
    def setUp(self):
        self.ops = connections["default"].ops

    def test_date_trunc_sql(self):
        cases = {
            "year": f"TRUNC({COL}, 'yyyy')",
            "quarter": f"TRUNC({COL}, 'q')",
            "month": f"TRUNC({COL}, 'mm')",
            "day": f"TRUNC({COL}, 'dd')",
        }
        for lookup, sql in cases.items():
            with self.subTest(lookup=lookup):
                self.assertEqual(self.ops.date_trunc_sql(lookup, COL, ()), (sql, ()))
        self.assertEqual(
            self.ops.date_trunc_sql("week", COL, ("p",)),
            (f"ADDDATE(CAST({COL} AS DATE), -WEEKDAY({COL}))", ("p", "p")),
        )

    def test_datetime_trunc_sql(self):
        self.assertEqual(
            self.ops.datetime_trunc_sql("month", COL, (), None),
            (f"CAST(TRUNC({COL}, 'mm') AS DATETIME)", ()),
        )
        self.assertEqual(
            self.ops.datetime_trunc_sql("hour", COL, (), None),
            (f"CAST(DATE_FORMAT({COL}, %s) AS DATETIME)", ("%Y-%m-%d %H:00:00",)),
        )
        self.assertEqual(
            self.ops.datetime_trunc_sql("second", COL, (), None),
            (f"CAST(DATE_FORMAT({COL}, %s) AS DATETIME)", ("%Y-%m-%d %H:%i:%s",)),
        )

    def test_time_trunc_sql(self):
        self.assertEqual(
            self.ops.time_trunc_sql("minute", COL, ()),
            (f"CAST(TIME_FORMAT({COL}, %s) AS TIME)", ("%H:%i:00",)),
        )

    def test_datetime_casts(self):
        self.assertEqual(
            self.ops.datetime_cast_date_sql(COL, (), None), (f"CAST({COL} AS DATE)", ())
        )
        self.assertEqual(
            self.ops.datetime_cast_time_sql(COL, (), None), (f"CAST({COL} AS TIME)", ())
        )


class TimeZoneConversionTests(TestCase):
    def setUp(self):
        self.ops = connections["default"].ops

    def test_other_time_zone_is_converted_with_new_time(self):
        self.assertEqual(
            self.ops.datetime_extract_sql("hour", COL, ("p",), "Asia/Seoul"),
            (f"EXTRACT(HOUR FROM NEW_TIME({COL}, %s, %s))", ("p", "UTC", "Asia/Seoul")),
        )

    def test_fixed_offset_names_become_offsets(self):
        sql, params = self.ops.datetime_cast_date_sql(COL, (), "UTC+05:30")
        self.assertEqual(
            (sql, params), (f"CAST(NEW_TIME({COL}, %s, %s) AS DATE)", ("UTC", "+05:30"))
        )

    def test_time_truncation_of_a_datetime_is_converted(self):
        self.assertEqual(
            self.ops.time_trunc_sql("hour", COL, (), "Asia/Seoul"),
            (
                f"CAST(TIME_FORMAT(NEW_TIME({COL}, %s, %s), %s) AS TIME)",
                ("UTC", "Asia/Seoul", "%H:00:00"),
            ),
        )

    def test_connection_time_zone_needs_no_conversion(self):
        self.assertEqual(
            self.ops.datetime_extract_sql("hour", COL, (), "UTC"), (f"EXTRACT(HOUR FROM {COL})", ())
        )
        self.assertEqual(
            self.ops.datetime_extract_sql("hour", COL, (), None), (f"EXTRACT(HOUR FROM {COL})", ())
        )


class AdaptDateAndTimeTests(TestCase):
    """Dates and times reach pycubrid as objects, which it binds as DATE and TIME literals."""

    def setUp(self):
        self.ops = connections["default"].ops

    def test_date_and_time_pass_through(self):
        from datetime import date, time

        self.assertEqual(self.ops.adapt_datefield_value(date(1970, 1, 1)), date(1970, 1, 1))
        self.assertEqual(self.ops.adapt_timefield_value(time(17, 0)), time(17, 0))
        self.assertIsNone(self.ops.adapt_datefield_value(None))
        self.assertIsNone(self.ops.adapt_timefield_value(None))

    def test_aware_time_is_rejected(self):
        from datetime import time, timezone

        with self.assertRaises(ValueError):
            self.ops.adapt_timefield_value(time(17, 0, tzinfo=timezone.utc))
