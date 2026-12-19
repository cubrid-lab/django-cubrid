"""Column types and value conversion for model fields, checked without a database."""

import uuid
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

from django_pycubrid import database


class Flagged(models.Model):
    flag = models.BooleanField()

    class Meta:
        app_label = "field_types"


class ColumnTypeTests(TestCase):
    def test_column_types(self):
        connection = connections["default"]
        cases = [
            (models.SlugField(), "VARCHAR(50)"),
            (models.FileField(max_length=200), "VARCHAR(200)"),
            (models.FilePathField(), "VARCHAR(100)"),
            (models.UUIDField(), "CHAR(32)"),
            (models.BinaryField(), "BIT VARYING"),
            (models.DurationField(), "BIGINT"),
            (models.PositiveSmallIntegerField(), "SMALLINT"),
            (models.PositiveIntegerField(), "INTEGER"),
            (models.PositiveBigIntegerField(), "BIGINT"),
            (models.GenericIPAddressField(), "VARCHAR(39)"),
        ]
        for field, expected in cases:
            with self.subTest(field=type(field).__name__):
                self.assertEqual(field.db_type(connection), expected)

    def test_positive_fields_get_no_check_constraint(self):
        connection = connections["default"]
        self.assertIsNone(models.PositiveIntegerField().db_check(connection))
        self.assertFalse(connection.features.supports_column_check_constraints)
        self.assertFalse(connection.features.supports_table_check_constraints)

    def test_json_field_stays_unsupported(self):
        self.assertFalse(connections["default"].features.supports_json_field)


class ValueConversionTests(TestCase):
    def test_binary_accepts_memoryview(self):
        self.assertEqual(database.Binary(memoryview(b"abc")), b"abc")
        self.assertEqual(database.Binary(b"abc"), b"abc")
        self.assertEqual(database.Binary(bytearray(b"abc")), b"abc")

    def test_uuid_column_values_become_uuids(self):
        ops = connections["default"].ops
        value = "12345678123456781234567812345678"
        self.assertEqual(ops.convert_uuidfield_value(value, None, None), uuid.UUID(value))
        self.assertIsNone(ops.convert_uuidfield_value(None, None, None))

    def test_boolean_filters_compare_with_true_or_false(self):
        for value in (True, False):
            with self.subTest(value=value):
                query = Flagged.objects.filter(flag=value).query
                sql, params = query.get_compiler(using="default").as_sql()
                where = sql[sql.index(" WHERE ") + len(" WHERE ") :]
                self.assertEqual(
                    (where, list(params)), ('"field_types_flagged"."flag" = %s', [value])
                )
