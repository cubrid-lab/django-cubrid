"""SQL compilers for CUBRID.

The only change from Django's compilers: duration expressions mark their non-duration
operand with its field type before DatabaseOperations.combine_duration_expression()
joins them, because CUBRID adds an integer to a TIME in seconds but to a DATETIME in
milliseconds.
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import FieldError
from django.db.models.expressions import BaseExpression, Combinable, DurationExpression
from django.db.models.sql import compiler

from .operations import DurationSQL, TemporalSQL

__all__ = [
    "SQLAggregateCompiler",
    "SQLCompiler",
    "SQLDeleteCompiler",
    "SQLInsertCompiler",
    "SQLUpdateCompiler",
]


def _internal_type(expression: Combinable) -> str | None:
    try:
        return str(expression.output_field.get_internal_type())  # type: ignore[attr-defined]
    except (AttributeError, FieldError):
        return None


class SQLCompiler(compiler.SQLCompiler):
    def compile(self, node: BaseExpression) -> tuple[str, Any]:
        if isinstance(node, DurationExpression) and not (
            self.connection.features.has_native_duration_field
        ):
            return self._compile_duration_expression(node)
        return super().compile(node)

    def _compile_duration_expression(self, node: DurationExpression) -> tuple[str, Any]:
        # Same as DurationExpression.as_sql(), plus the operand type marks.
        connection = self.connection
        connection.ops.check_expression_support(node)
        parts: list[str] = []
        params: list[Any] = []
        for side in (node.lhs, node.rhs):
            sql, side_params = node.compile(side, self, connection)
            if not isinstance(sql, DurationSQL):
                sql = TemporalSQL(sql, _internal_type(side))
            parts.append(sql)
            params.extend(side_params)
        return f"({connection.ops.combine_duration_expression(node.connector, parts)})", params


class SQLInsertCompiler(SQLCompiler, compiler.SQLInsertCompiler):
    pass


class SQLDeleteCompiler(SQLCompiler, compiler.SQLDeleteCompiler):
    pass


class SQLUpdateCompiler(SQLCompiler, compiler.SQLUpdateCompiler):
    pass


class SQLAggregateCompiler(SQLCompiler, compiler.SQLAggregateCompiler):
    pass
