"""SQL compilers for CUBRID.

Two changes from Django's compilers:

- Duration expressions mark their non-duration operand with its field type before
  DatabaseOperations.combine_duration_expression() joins them, because CUBRID adds an
  integer to a TIME in seconds but to a DATETIME in milliseconds.
- UPDATE and DELETE statements that contain a subquery get a ``/*+ RECOMPILE */``
  hint. CUBRID 11.4 caches one plan for statements that differ only in constants, and
  for an UPDATE or DELETE with an uncorrelated ``IN (SELECT ...)`` the cached plan
  kept the subquery's result from its first run: a later statement with other
  constants changed the rows the earlier one chose. SELECT statements aren't affected.
  The hint goes on every UPDATE or DELETE with a subquery, not only on ``IN (SELECT
  ...)``: telling the safe forms apart isn't worth the risk, and it costs only the
  plan cache for those statements.
"""

from __future__ import annotations

import re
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


_SUBQUERY = re.compile(r"\(\s*SELECT\b", re.IGNORECASE)


def recompile_with_subquery(sql: str, keyword: str) -> str:
    """Add CUBRID's RECOMPILE hint after ``keyword`` when ``sql`` has a subquery."""
    if sql.startswith(f"{keyword} ") and _SUBQUERY.search(sql):
        return f"{keyword} /*+ RECOMPILE */{sql[len(keyword) :]}"
    return sql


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


# Django's SQLDeleteCompiler and SQLUpdateCompiler take no arguments in as_sql(), unlike
# SQLCompiler, which these classes also inherit through this module's SQLCompiler.
class SQLDeleteCompiler(SQLCompiler, compiler.SQLDeleteCompiler):
    def as_sql(self) -> tuple[str, Any]:  # type: ignore[override]
        sql, params = super().as_sql()
        return recompile_with_subquery(sql, "DELETE"), params


class SQLUpdateCompiler(SQLCompiler, compiler.SQLUpdateCompiler):
    def as_sql(self) -> tuple[str, Any]:  # type: ignore[override]
        sql, params = super().as_sql()
        return recompile_with_subquery(sql, "UPDATE"), params


class SQLAggregateCompiler(SQLCompiler, compiler.SQLAggregateCompiler):
    pass
