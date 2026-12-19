"""UPDATE and DELETE SQL with subqueries, checked without a database."""

from unittest import TestCase

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

from django.db import models
from django.db.models.sql.subqueries import DeleteQuery

from django_pycubrid.compiler import recompile_with_subquery


class Owner(models.Model):
    name = models.CharField(max_length=60)

    class Meta:
        app_label = "dml_sql"


class Pet(models.Model):
    name = models.CharField(max_length=60)
    owner = models.ForeignKey(Owner, models.CASCADE)

    class Meta:
        app_label = "dml_sql"


def delete_sql(queryset):
    query = queryset.query.chain(DeleteQuery)
    return query.get_compiler(using="default").as_sql()


def update_sql(queryset, **values):
    query = queryset.query.chain(models.sql.UpdateQuery)
    query.add_update_values(values)
    return query.get_compiler(using="default").as_sql()


class RecompileHintTests(TestCase):
    """CUBRID's cached plan for UPDATE or DELETE kept a subquery's first result."""

    def test_delete_with_a_subquery_is_recompiled(self):
        chosen = Owner.objects.filter(pk=3).values("pk")
        sql, params = delete_sql(Pet.objects.filter(owner__in=chosen))
        self.assertTrue(sql.startswith('DELETE /*+ RECOMPILE */ FROM "dml_sql_pet" WHERE'), sql)
        self.assertIn("IN (SELECT", sql)
        self.assertEqual(list(params), [3])

    def test_delete_through_a_join_is_recompiled(self):
        # Django deletes WHERE pk IN (SELECT ...) when the filter needs a join.
        sql, _ = delete_sql(Pet.objects.filter(owner__name="x"))
        self.assertTrue(sql.startswith("DELETE /*+ RECOMPILE */ FROM "), sql)

    def test_update_with_a_subquery_is_recompiled(self):
        chosen = Owner.objects.filter(pk=3).values("pk")
        sql, params = update_sql(Pet.objects.filter(owner__in=chosen), name="y")
        self.assertTrue(sql.startswith('UPDATE /*+ RECOMPILE */ "dml_sql_pet" SET'), sql)
        self.assertEqual(list(params), ["y", 3])

    def test_statements_without_a_subquery_are_unchanged(self):
        sql, _ = delete_sql(Pet.objects.filter(pk__in=[1, 2]))
        self.assertTrue(sql.startswith('DELETE FROM "dml_sql_pet" WHERE'), sql)
        sql, _ = update_sql(Pet.objects.filter(pk=1), name="y")
        self.assertTrue(sql.startswith('UPDATE "dml_sql_pet" SET'), sql)

    def test_helper(self):
        self.assertEqual(
            recompile_with_subquery("DELETE FROM t WHERE a IN ( select b FROM u)", "DELETE"),
            "DELETE /*+ RECOMPILE */ FROM t WHERE a IN ( select b FROM u)",
        )
        self.assertEqual(recompile_with_subquery("", "UPDATE"), "")
        self.assertEqual(
            recompile_with_subquery("UPDATE t SET a = 1 WHERE b = 2", "UPDATE"),
            "UPDATE t SET a = 1 WHERE b = 2",
        )
