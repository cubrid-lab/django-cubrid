from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.base.operations import BaseDatabaseOperations
from django.db.models.expressions import Expression
from django.utils import timezone


class DatabaseOperations(BaseDatabaseOperations):
    def lookup_cast(self, lookup_type: str, internal_type: str | None = None) -> str:
        # Case-insensitive pattern lookups compare UPPER() of both sides; the right-hand
        # side gets UPPER() from DatabaseWrapper.operators and pattern_ops.
        if lookup_type in ("iexact", "icontains", "istartswith", "iendswith"):
            return "UPPER(%s)"
        return "%s"

    def quote_name(self, name: str) -> str:
        if name.startswith('"') and name.endswith('"'):
            return name
        return '"' + name.replace('"', '""') + '"'

    # django-stubs 5.2.9 declares the base return type as ``str | None``; Django's own
    # backends return an integer row count here, as this one does.
    def no_limit_value(self) -> int:  # type: ignore[override]
        return 2**63 - 1

    # django-stubs 5.2.9 declares ``-> str | None``; Django passes the value straight to
    # the driver, and pycubrid binds a naive datetime directly.
    def adapt_datetimefield_value(  # type: ignore[override]
        self, value: datetime | None
    ) -> datetime | None:
        if value is not None and timezone.is_aware(value):
            return timezone.make_naive(value, self.connection.timezone)
        return value

    def get_db_converters(self, expression: Expression) -> list[Any]:
        converters = super().get_db_converters(expression)
        if expression.output_field.get_internal_type() == "DateTimeField":
            converters.append(self.convert_datetimefield_value)
        if expression.output_field.get_internal_type() == "BooleanField":
            converters.append(self.convert_booleanfield_value)
        return converters

    def convert_datetimefield_value(
        self, value: datetime | None, expression: Expression, connection: BaseDatabaseWrapper
    ) -> datetime | None:
        if value is not None and connection.timezone and timezone.is_naive(value):
            return timezone.make_aware(value, connection.timezone)
        return value

    def convert_booleanfield_value(
        self, value: Any, expression: Expression, connection: BaseDatabaseWrapper
    ) -> bool | None:
        return None if value is None else bool(value)
