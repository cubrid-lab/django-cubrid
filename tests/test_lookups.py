"""SQL generated for pattern and comparison lookups, checked without a database."""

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
from django.db.models import CharField, Exists, F, OuterRef, Value
from django.db.models.lookups import Exact, LessThan


class Entry(models.Model):
    name = models.CharField(max_length=60)
    count = models.IntegerField(default=0)

    class Meta:
        app_label = "lookup_sql"


def where_sql(queryset):
    sql, params = queryset.query.get_compiler(using="default").as_sql()
    return sql[sql.index(" WHERE ") + len(" WHERE ") :], list(params)


COLUMN = '"lookup_sql_entry"."name"'


class ValueLookupTests(TestCase):
    def test_pattern_lookups_bind_escaped_values(self):
        cases = {
            "exact": (f"{COLUMN} = %s", "a%_\\b"),
            "iexact": (f"UPPER({COLUMN}) = UPPER(%s)", "a%_\\b"),
            "contains": (f"{COLUMN} LIKE %s ESCAPE '\\'", "%a\\%\\_\\\\b%"),
            "icontains": (f"UPPER({COLUMN}) LIKE UPPER(%s) ESCAPE '\\'", "%a\\%\\_\\\\b%"),
            "startswith": (f"{COLUMN} LIKE %s ESCAPE '\\'", "a\\%\\_\\\\b%"),
            "istartswith": (f"UPPER({COLUMN}) LIKE UPPER(%s) ESCAPE '\\'", "a\\%\\_\\\\b%"),
            "endswith": (f"{COLUMN} LIKE %s ESCAPE '\\'", "%a\\%\\_\\\\b"),
            "iendswith": (f"UPPER({COLUMN}) LIKE UPPER(%s) ESCAPE '\\'", "%a\\%\\_\\\\b"),
        }
        for lookup, (expected_sql, expected_param) in cases.items():
            with self.subTest(lookup=lookup):
                sql, params = where_sql(Entry.objects.filter(**{f"name__{lookup}": "a%_\\b"}))
                self.assertEqual(sql, expected_sql)
                self.assertEqual(params, [expected_param])

    def test_regex_lookups(self):
        sql, params = where_sql(Entry.objects.filter(name__regex="^A"))
        self.assertEqual((sql, params), (f"{COLUMN} REGEXP BINARY %s", ["^A"]))
        sql, params = where_sql(Entry.objects.filter(name__iregex="^a"))
        self.assertEqual((sql, params), (f"{COLUMN} REGEXP %s", ["^a"]))

    def test_comparison_and_in_lookups(self):
        count = '"lookup_sql_entry"."count"'
        for lookup, operator in (("gt", ">"), ("gte", ">="), ("lt", "<"), ("lte", "<=")):
            with self.subTest(lookup=lookup):
                sql, params = where_sql(Entry.objects.filter(**{f"count__{lookup}": 3}))
                self.assertEqual((sql, params), (f"{count} {operator} %s", [3]))
        sql, params = where_sql(Entry.objects.filter(count__in=[1, 2]))
        self.assertEqual((sql, params), (f"{count} IN (%s, %s)", [1, 2]))


class ExpressionLookupTests(TestCase):
    """With an expression on the right, wildcards are escaped in SQL instead of Python."""

    escaped = "REPLACE(REPLACE(REPLACE(%s, '\\', '\\\\'), '%%', '\\%%'), '_', '\\_')"

    def test_pattern_lookups_escape_expressions_in_sql(self):
        cases = {
            "contains": f"{COLUMN} LIKE '%%' || {self.escaped} || '%%' ESCAPE '\\'",
            "icontains": f"UPPER({COLUMN}) LIKE '%%' || UPPER({self.escaped}) || '%%' ESCAPE '\\'",
            "startswith": f"{COLUMN} LIKE {self.escaped} || '%%' ESCAPE '\\'",
            "istartswith": f"UPPER({COLUMN}) LIKE UPPER({self.escaped}) || '%%' ESCAPE '\\'",
            "endswith": f"{COLUMN} LIKE '%%' || {self.escaped} ESCAPE '\\'",
            "iendswith": f"UPPER({COLUMN}) LIKE '%%' || UPPER({self.escaped}) ESCAPE '\\'",
        }
        for lookup, expected_sql in cases.items():
            with self.subTest(lookup=lookup):
                pattern = Value("a_", output_field=CharField())
                queryset = Entry.objects.filter(**{f"name__{lookup}": pattern})
                sql, params = where_sql(queryset)
                self.assertEqual(sql, expected_sql)
                self.assertEqual(params, ["a_"])

    def test_iexact_with_an_expression_is_an_equality_test(self):
        # Wildcards in the other column must not act as patterns, so iexact compares
        # with = instead of LIKE and needs no escaping.
        queryset = Entry.objects.filter(name__iexact=F("name"))
        self.assertEqual(where_sql(queryset), (f"UPPER({COLUMN}) = UPPER(({COLUMN}))", []))
        queryset = Entry.objects.filter(name__iexact=Value("a_%", output_field=CharField()))
        self.assertEqual(where_sql(queryset), (f"UPPER({COLUMN}) = UPPER(%s)", ["a_%"]))

    def test_every_pattern_lookup_has_an_operator(self):
        wrapper = connections["default"]
        for lookup in wrapper.pattern_ops:
            with self.subTest(lookup=lookup):
                self.assertIn(lookup, wrapper.operators)


class ExistsComparisonTests(TestCase):
    """EXISTS(...) and other conditions are wrapped in CASE WHEN before a comparison."""

    def test_exists_compared_with_exists(self):
        exists = Exists(Entry.objects.filter(pk=OuterRef("pk")))
        sql, params = where_sql(Entry.objects.filter(Exact(exists, exists)))
        self.assertEqual(sql.count("CASE WHEN EXISTS("), 2, sql)
        self.assertRegex(sql, r"^CASE WHEN EXISTS\(.*\) THEN %s ELSE %s END = \(CASE WHEN ")
        self.assertEqual(params, [1, True, False, 1, True, False])

    def test_exists_compared_with_a_lookup(self):
        exists = Exists(Entry.objects.filter(pk=OuterRef("pk")))
        queryset = Entry.objects.filter(Exact(exists, LessThan(F("count"), 3)))
        sql, params = where_sql(queryset)
        self.assertTrue(sql.startswith("CASE WHEN EXISTS("), sql)
        self.assertTrue(
            sql.endswith('= (CASE WHEN "lookup_sql_entry"."count" < %s THEN %s ELSE %s END)'),
            sql,
        )
        self.assertEqual(params, [1, True, False, 3, True, False])

    def test_exists_compared_with_a_boolean_stays_a_condition(self):
        exists = Exists(Entry.objects.filter(pk=OuterRef("pk")))
        sql, _ = where_sql(Entry.objects.filter(Exact(exists, True)))
        self.assertTrue(sql.startswith("EXISTS("), sql)
        sql, _ = where_sql(Entry.objects.filter(Exact(exists, False)))
        self.assertTrue(sql.startswith("NOT EXISTS("), sql)

    def test_plain_lookups_are_not_wrapped(self):
        sql, params = where_sql(Entry.objects.filter(count__lt=F("count")))
        self.assertEqual(sql, '"lookup_sql_entry"."count" < ("lookup_sql_entry"."count")')


class IExactValueTests(TestCase):
    def test_iexact_values_are_bound_as_unescaped_strings(self):
        ops = connections["default"].ops
        self.assertEqual(ops.prep_for_iexact_query("a_%\\b"), "a_%\\b")
        self.assertEqual(ops.prep_for_iexact_query(5), "5")


class RandomFunctionTests(TestCase):
    def test_random_compiles_to_drandom(self):
        from django.db.models.functions.math import Random

        sql, params = Entry.objects.annotate(r=Random()).query.get_compiler("default").as_sql()
        self.assertIn("DRANDOM()", sql)
        self.assertNotIn("RANDOM() AS", sql.replace("DRANDOM()", ""))
        self.assertEqual(list(params), [])

    def test_order_by_random_uses_per_row_function(self):
        sql, params = Entry.objects.order_by("?").query.get_compiler("default").as_sql()
        self.assertIn("ORDER BY DRANDOM()", sql)
        self.assertEqual(list(params), [])


class MathFunctionTests(TestCase):
    def test_ceil_annotation_and_transform_compile_to_ceil(self):
        from django.db.models import IntegerField
        from django.db.models.functions.math import Ceil

        sql, params = Entry.objects.annotate(c=Ceil("count")).query.get_compiler("default").as_sql()
        self.assertIn('CEIL("lookup_sql_entry"."count")', sql)
        self.assertNotIn("CEILING(", sql)
        self.assertEqual(list(params), [])

        IntegerField.register_lookup(Ceil)
        try:
            where, wparams = where_sql(Entry.objects.filter(count__ceil=3))
        finally:
            IntegerField._unregister_lookup(Ceil)
        self.assertIn('CEIL("lookup_sql_entry"."count")', where)
        self.assertNotIn("CEILING(", where)
        self.assertEqual(list(wparams), [3])

    def test_log_compiles_with_ln_and_preserves_param_order(self):
        from django.db.models import Value
        from django.db.models.functions.math import Log

        sql, params = (
            Entry.objects.annotate(lg=Log(Value(2), Value(8)))
            .query.get_compiler("default")
            .as_sql()
        )
        self.assertIn("(LN(%s) / LN(%s))", sql)
        self.assertNotIn("LOG(", sql)
        self.assertEqual(list(params), [8, 2])
