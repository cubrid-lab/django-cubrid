from __future__ import annotations

import math
import re
import sys
import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import TYPE_CHECKING, Any, cast

from django.conf import settings
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.base.operations import BaseDatabaseOperations

# django-stubs 5.2.9 has no stub for this helper, which Django 5.2 defines and its MySQL
# and Oracle backends use.
from django.db.backends.utils import split_tzname_delta  # type: ignore[attr-defined]
from django.db.models.expressions import (
    Case,
    Exists,
    Expression,
    ExpressionWrapper,
    RawSQL,
    When,
)
from django.db.models.functions.math import Ceil, Log, Random
from django.db.models.lookups import Exact, Lookup
from django.db.models.sql.where import WhereNode
from django.utils import timezone
from django.utils.encoding import force_str

if TYPE_CHECKING:
    from .introspection import DatabaseIntrospection


# EXTRACT(<unit> FROM ...) units that match Django's lookup names directly.
_EXTRACT_UNITS = {
    "year": "YEAR",
    "month": "MONTH",
    "day": "DAY",
    "hour": "HOUR",
    "minute": "MINUTE",
    "second": "SECOND",
}
# TRUNC(<date or datetime>, <format>) returns a DATE.
_TRUNC_FORMATS = {"year": "yyyy", "quarter": "q", "month": "mm", "day": "dd"}
_TIME_FORMATS = {"hour": "%H:00:00", "minute": "%H:%i:00", "second": "%H:%i:%s"}
_DATETIME_FORMATS = {
    "hour": "%Y-%m-%d %H:00:00",
    "minute": "%Y-%m-%d %H:%i:00",
    "second": "%Y-%m-%d %H:%i:%s",
}
# Django's SQL placeholders, before base.convert_placeholders turns them into "?".
PARAMETER_TOKEN = re.compile(r"%%|%s")
# A subnormal double is shown as an exact product of two normal doubles, as pycubrid
# sends it: CUBRID rejects subnormal literals.
_SUBNORMAL_SHIFT = 600
_SUBNORMAL_UNSCALE = repr(math.ldexp(1.0, -_SUBNORMAL_SHIFT))


def _float_literal(value: float) -> str:
    # pycubrid 1.18's forms: -0.0e0 keeps the sign of negative zero (a plain -0.0 is
    # NUMERIC and loses it), and a subnormal becomes (normal * 2**-600).
    magnitude = math.fabs(value)
    if magnitude == 0.0:
        return "-0.0e0" if math.copysign(1.0, value) < 0 else "0.0"
    if magnitude < sys.float_info.min:
        return f"({float.__repr__(math.ldexp(value, _SUBNORMAL_SHIFT))} * {_SUBNORMAL_UNSCALE})"
    return float.__repr__(value)


def _decimal_literal(value: Decimal) -> str:
    # Fixed-point digits, as pycubrid sends them. A value CUBRID can't take as a
    # NUMERIC literal (over 38 digits, or not finite) keeps its compact str() form,
    # so a huge exponent is never expanded.
    if not value.is_finite():
        return str(value)
    _, digits, exponent = value.as_tuple()
    assert isinstance(exponent, int)
    if exponent >= 0:
        precision = len(digits) + exponent if value else 1
    else:
        precision = max(len(digits), -exponent)
    return str(value) if precision > 38 else format(value, "f")


# A zone key pycubrid writes into a DATETIMETZ literal, and an alphabetic abbreviation
# it appends for the second occurrence of a repeated wall time.
_TZ_KEY = re.compile(r"[A-Za-z0-9_+/-]+")
_TZ_ABBREV = re.compile(r"[A-Za-z]{3,6}")


def _offset_zone(offset: timedelta) -> str:
    sign = "-" if offset.days < 0 else "+"
    minutes = abs(int(offset.total_seconds())) // 60
    return f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def _zone(value: datetime, offset: timedelta) -> str:
    # pycubrid 1.18 keeps the region of a tzinfo with an IANA key (zoneinfo.ZoneInfo),
    # so CUBRID applies its own rules for that region. For the second occurrence of a
    # repeated wall time (fold=1) the region alone would select the first one, so it
    # adds the alphabetic abbreviation ("Europe/Zurich CET") when that differs from
    # the first occurrence's, and otherwise uses the numeric offset. Other tzinfos,
    # such as datetime.timezone, use the numeric offset.
    key = getattr(value.tzinfo, "key", None)
    if not isinstance(key, str) or not _TZ_KEY.fullmatch(key):
        return _offset_zone(offset)
    first = value.replace(fold=0)
    second = value.replace(fold=1)
    first_offset = first.utcoffset()
    second_offset = second.utcoffset()
    if (
        first_offset is None
        or second_offset is None
        or first_offset <= second_offset
        or not value.fold
    ):
        return key
    name = second.tzname()
    other = first.tzname()
    if type(name) is str and type(other) is str and name != other and _TZ_ABBREV.fullmatch(name):
        return f"{key} {name}"
    return _offset_zone(second_offset)


def _string_literal(value: str, no_backslash_escapes: bool) -> str:
    # pycubrid's escape_string(): quotes are doubled; when the server processes
    # backslash escapes (no_backslash_escapes=no), backslashes are doubled too and a
    # CR or LF gets a backslash in front of it.
    if not no_backslash_escapes:
        value = value.replace("\\", "\\\\").replace("\r", "\\\r").replace("\n", "\\\n")
    return "'" + value.replace("'", "''") + "'"


def sql_literal(value: Any, *, no_backslash_escapes: bool = True) -> str:
    """Render a query parameter as a CUBRID literal, for display only.

    pycubrid binds parameters by writing them into the SQL text on the client; these
    literals follow the same forms. Strings double their quotes; with
    ``no_backslash_escapes=False`` (the server's ``no_backslash_escapes=no``) they
    also escape backslashes, CR and LF, as pycubrid does on such a connection.
    DATETIME keeps milliseconds and TIME whole seconds, as the server stores them.
    """
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        return _float_literal(value)
    if isinstance(value, int):
        return str(int(value))
    if isinstance(value, Decimal):
        return _decimal_literal(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "X'" + bytes(value).hex() + "'"
    if isinstance(value, datetime):
        text = (
            f"{value.year:04d}-{value.month:02d}-{value.day:02d} "
            f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}."
            f"{value.microsecond // 1000:03d}"
        )
        offset = value.utcoffset()
        if offset is None:
            return f"DATETIME'{text}'"
        return f"DATETIMETZ'{text} {_zone(value, offset)}'"
    if isinstance(value, date):
        return f"DATE'{value.year:04d}-{value.month:02d}-{value.day:02d}'"
    if isinstance(value, time):
        return f"TIME'{value.hour:02d}:{value.minute:02d}:{value.second:02d}'"
    return _string_literal(str(value), no_backslash_escapes)


# Subtracting two values of the same temporal type returns an integer in this unit:
# milliseconds for DATETIME, days for DATE, seconds for TIME. DurationField holds
# microseconds, so subtract_temporals() multiplies by these factors.
_TEMPORAL_UNITS = {
    "DateTimeField": ("DATETIME", 1000),
    "DateField": ("DATE", 86_400_000_000),
    "TimeField": ("TIME", 1_000_000),
}


class DurationSQL(str):
    """SQL of a DurationField operand (BIGINT microseconds) in a duration expression.

    format_for_duration_arithmetic() returns the operand's SQL unchanged but marked
    with this type, so combine_duration_expression() can tell which side holds the
    duration.
    """


class TemporalSQL(str):
    """SQL of the other operand of a duration expression, marked with its field type.

    The backend's compiler (django_pycubrid.compiler) adds the mark; without it the
    operand is treated as a DATETIME.
    """

    internal_type: str | None

    def __new__(cls, sql: str, internal_type: str | None) -> TemporalSQL:
        obj = super().__new__(cls, sql)
        obj.internal_type = internal_type
        return obj


def lookup_as_cubrid(
    self: Lookup[Any], compiler: Any, connection: BaseDatabaseWrapper
) -> tuple[str, Any]:
    """Compile a lookup whose operands may be conditions, such as ``Exists()``.

    CUBRID can't compare ``EXISTS(...)`` or another condition with a value ("' exists '
    operator is not defined on type integer"), so such operands are wrapped in
    ``CASE WHEN ... THEN 1 ELSE 0 END`` first, as Django's ``Lookup.as_oracle`` does.
    ``Exact(condition, True)`` and ``Exact(condition, False)`` keep their plain form:
    ``Exact.as_sql`` already writes them as the condition and its negation.
    """
    if isinstance(self, Exact) and isinstance(self.rhs, bool):
        return self.as_sql(compiler, connection)
    wrapped = False
    operands = []
    for operand in (self.lhs, self.rhs):
        if connection.ops.conditional_expression_supported_in_where_clause(operand):
            operand = Case(When(operand, then=True), default=False)
            wrapped = True
        operands.append(operand)
    lookup = type(self)(*operands) if wrapped else self
    return lookup.as_sql(compiler, connection)


# The SQL compiler calls as_<vendor>() when a node defines it, which is how Django
# documents adding backend-specific SQL for its expressions and lookups. Lookup
# subclasses inherit it; none of them define as_cubrid.
setattr(Lookup, "as_cubrid", lookup_as_cubrid)


def random_as_cubrid(
    self: Random, compiler: Any, connection: BaseDatabaseWrapper
) -> tuple[str, list[Any]]:
    """Compile ``Random()`` to CUBRID's per-row float ``DRANDOM()`` (0.0..1.0)."""
    return "DRANDOM()", []


setattr(Random, "as_cubrid", random_as_cubrid)


def ceil_as_cubrid(
    self: Ceil, compiler: Any, connection: BaseDatabaseWrapper
) -> tuple[str, list[Any]]:
    """Compile ``Ceil()`` to CUBRID's ``CEIL()`` instead of ``CEILING()``."""
    return self.as_sql(compiler, connection, function="CEIL")


def log_as_cubrid(
    self: Log, compiler: Any, connection: BaseDatabaseWrapper
) -> tuple[str, list[Any]]:
    """Compile ``Log(base, value)`` to ``(LN(value) / LN(base))`` for CUBRID."""
    base_sql, base_params = compiler.compile(self.source_expressions[0])
    value_sql, value_params = compiler.compile(self.source_expressions[1])
    return f"(LN({value_sql}) / LN({base_sql}))", [*value_params, *base_params]


setattr(Ceil, "as_cubrid", ceil_as_cubrid)
setattr(Log, "as_cubrid", log_as_cubrid)


class DatabaseOperations(BaseDatabaseOperations):
    compiler_module = "django_pycubrid.compiler"

    def lookup_cast(self, lookup_type: str, internal_type: str | None = None) -> str:
        # Case-insensitive pattern lookups compare UPPER() of both sides; the right-hand
        # side gets UPPER() from DatabaseWrapper.operators and pattern_ops.
        if lookup_type in ("iexact", "icontains", "istartswith", "iendswith"):
            return "UPPER(%s)"
        return "%s"

    def _literals(self, params: Sequence[Any]) -> list[str] | None:
        # The literals pycubrid writes for these parameters in the backslash mode it
        # negotiated for the open connection (it probes the server at connect time
        # unless OPTIONS pins it). Without a known mode, None if any literal depends
        # on it.
        mode = getattr(self.connection.connection, "_no_backslash_escapes", None)
        if isinstance(mode, bool):
            return [sql_literal(param, no_backslash_escapes=mode) for param in params]
        literals = [sql_literal(param) for param in params]
        for param, literal in zip(params, literals):
            if literal != sql_literal(param, no_backslash_escapes=False):
                return None
        return literals

    def last_executed_query(self, cursor: Any, sql: str, params: Any) -> str:
        # Used for connection.queries and the django.db.backends log; the statement
        # itself is always executed with parameters. Falls back to the base form
        # ("QUERY = ... - PARAMS = ...") for executemany() parameter lists, anything
        # whose placeholders don't line up with the parameters, and a parameter whose
        # literal depends on a backslash mode that isn't known. When the debug cursor
        # (base.CursorDebugWrapper) saw the statement reach the backend's cursor, that
        # statement is reported: Django passes ``sql`` as it was before execute
        # wrappers (connection.execute_wrapper()) ran.
        executed = getattr(cursor, "executed_query", None)
        if isinstance(executed, str):
            return executed
        if params is None:
            return sql
        if (
            isinstance(params, (list, tuple))
            and not any(isinstance(param, (list, tuple)) for param in params)
            and sum(token == "%s" for token in PARAMETER_TOKEN.findall(sql)) == len(params)
        ):
            try:
                rendered = self._literals(params)
            except Exception:
                # A parameter pycubrid can't bind either, such as one whose tzinfo
                # raises; Django calls this while reporting the query's own error.
                rendered = None
            if rendered is not None:
                literals = iter(rendered)

                def render(match: re.Match[str]) -> str:
                    if match[0] == "%%":
                        return "%"
                    literal = next(literals)
                    # A negative number right after a "-" would form "--", a line
                    # comment; pycubrid inserts a space there at execution, and so
                    # does this. No rendered literal ends with "-".
                    if literal.startswith("-") and sql[match.start() - 1 : match.start()] == "-":
                        return " " + literal
                    return literal

                return PARAMETER_TOKEN.sub(render, sql)
        result: str = super().last_executed_query(cursor, sql, params)
        return result

    def prep_for_iexact_query(self, x: str) -> str:
        # iexact compiles to "UPPER(column) = UPPER(%s)" (DatabaseWrapper.operators),
        # so the value is compared as it is, without LIKE escaping. The base class
        # aliases this to prep_for_like_query; like it, bind the value as a string.
        return force_str(x)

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

    # pycubrid renders a date or time parameter as a typed DATE'...' or TIME'...'
    # literal, so it keeps its type in expressions such as COALESCE(MIN(col), %s); the
    # base class's ISO strings would be VARCHAR. django-stubs 5.2.9 declares
    # ``-> str | None`` for both methods.
    def adapt_datefield_value(self, value: date | None) -> date | None:  # type: ignore[override]
        return value

    def adapt_timefield_value(  # type: ignore[override]
        self, value: datetime | time | None
    ) -> datetime | time | None:
        if value is not None and timezone.is_aware(value):
            raise ValueError("Django does not support timezone-aware times.")
        return value

    def sql_flush(
        self,
        style: Any,
        tables: Sequence[str],
        *,
        reset_sequences: bool = False,
        allow_cascade: bool = False,
    ) -> list[str]:
        # Used by the flush command and by TransactionTestCase between tests. Sequence
        # resets are not supported (DatabaseFeatures.supports_sequence_reset is False).
        # CUBRID checks foreign keys on every statement and can't defer them, so rows
        # are deleted from referencing tables first. Nullable keys that point back
        # into a cycle (or at their own table) are set to NULL before the deletes.
        # With allow_cascade (TransactionTestCase.available_apps, or call_command("flush", allow_cascade=True)),
        # tables outside the set whose rows reference it are emptied too, as CASCADE
        # does on other backends.
        tables = list(tables)
        introspection = cast("DatabaseIntrospection", self.connection.introspection)
        if allow_cascade and tables:
            tables += cascade_tables(tables, introspection._foreign_key_edges())
        keys = introspection._flush_foreign_keys(tables)
        order, to_clear = flush_order(tables, keys)
        update, set_, delete, from_ = (
            style.SQL_KEYWORD(word) for word in ("UPDATE", "SET", "DELETE", "FROM")
        )
        statements = [
            f"{update} {style.SQL_FIELD(self.quote_name(table))} {set_} "
            f"{style.SQL_FIELD(self.quote_name(column))} = {style.SQL_KEYWORD('NULL')}"
            for table, column in to_clear
        ]
        statements += [f"{delete} {from_} {style.SQL_FIELD(self.quote_name(t))}" for t in order]
        return statements

    def conditional_expression_supported_in_where_clause(self, expression: Any) -> bool:
        # BooleanField is a SMALLINT column, which CUBRID rejects as a bare WHERE
        # condition ("operand must be logical expression"), so Django compares it with
        # True instead. Same rule as Django's Oracle backend.
        if isinstance(expression, (Exists, Lookup, WhereNode)):
            return True
        if isinstance(expression, ExpressionWrapper) and expression.conditional:
            return self.conditional_expression_supported_in_where_clause(expression.expression)
        if isinstance(expression, RawSQL) and expression.conditional:
            return True
        return False

    def get_db_converters(self, expression: Expression) -> list[Any]:
        converters = super().get_db_converters(expression)
        if expression.output_field.get_internal_type() == "DateTimeField":
            converters.append(self.convert_datetimefield_value)
        if expression.output_field.get_internal_type() == "BooleanField":
            converters.append(self.convert_booleanfield_value)
        if expression.output_field.get_internal_type() == "UUIDField":
            converters.append(self.convert_uuidfield_value)
        return converters

    def convert_datetimefield_value(
        self, value: datetime | None, expression: Expression, connection: BaseDatabaseWrapper
    ) -> datetime | None:
        if value is not None and connection.timezone and timezone.is_naive(value):
            return timezone.make_aware(value, connection.timezone)
        return value

    def convert_uuidfield_value(
        self, value: str | None, expression: Expression, connection: BaseDatabaseWrapper
    ) -> uuid.UUID | None:
        return None if value is None else uuid.UUID(value)

    # CUBRID returns a DECIMAL when a duration is multiplied or divided by a decimal or a
    # float, which timedelta() doesn't accept.
    def convert_durationfield_value(
        self,
        value: int | float | Decimal | None,
        expression: Expression,
        connection: BaseDatabaseWrapper,
    ) -> timedelta | None:
        if value is None:
            return None
        if isinstance(value, int):
            return timedelta(microseconds=value)
        if isinstance(value, Decimal):
            # Rounded to whole microseconds directly: going through float would lose
            # precision past 2**53 microseconds (about 285 years). Half to even, as
            # timedelta rounds a float.
            return timedelta(microseconds=int(value.to_integral_value(ROUND_HALF_EVEN)))
        return timedelta(microseconds=float(value))

    # Duration arithmetic. DurationField is stored as BIGINT microseconds
    # (DatabaseFeatures.has_native_duration_field is False). CUBRID adds an integer to a
    # DATETIME as milliseconds and to a TIME as seconds, and subtracting two DATETIME,
    # DATE or TIME values gives milliseconds, days or seconds (see _TEMPORAL_UNITS).

    def format_for_duration_arithmetic(self, sql: str) -> str:
        return DurationSQL(sql)

    def combine_duration_expression(self, connector: str, sub_expressions: list[str]) -> str:
        lhs, rhs = sub_expressions
        if connector in ("+", "-") and isinstance(lhs, DurationSQL) != isinstance(rhs, DurationSQL):
            other = rhs if isinstance(lhs, DurationSQL) else lhs
            internal_type = other.internal_type if isinstance(other, TemporalSQL) else None
            if internal_type in (None, "DateTimeField", "DateField", "TimeField"):
                # A date plus a duration is a datetime, as in Django's other backends.
                cast, unit = (
                    ("TIME", 1_000_000) if internal_type == "TimeField" else ("DATETIME", 1000)
                )
                lhs, rhs = (
                    f"({side}) DIV {unit}"
                    if isinstance(side, DurationSQL)
                    else f"CAST({side} AS {cast})"
                    for side in (lhs, rhs)
                )
        return self.combine_expression(connector, [lhs, rhs])

    # django-stubs 5.2.9 types the arguments as ``Any``.
    def subtract_temporals(
        self, internal_type: str, lhs: tuple[str, Any], rhs: tuple[str, Any]
    ) -> tuple[str, tuple[Any, ...]]:
        if internal_type not in _TEMPORAL_UNITS:
            return super().subtract_temporals(internal_type, lhs, rhs)
        (lhs_sql, lhs_params), (rhs_sql, rhs_params) = lhs, rhs
        # CAST makes CURRENT_TIMESTAMP (Now(), a TIMESTAMP with whole seconds) and
        # parameters subtract in the field's own unit.
        cast, factor = _TEMPORAL_UNITS[internal_type]
        return (
            f"((CAST({lhs_sql} AS {cast}) - CAST({rhs_sql} AS {cast})) * {factor})",
            (*lhs_params, *rhs_params),
        )

    def convert_booleanfield_value(
        self, value: Any, expression: Expression, connection: BaseDatabaseWrapper
    ) -> bool | None:
        return None if value is None else bool(value)

    # Date and time functions. CUBRID DATETIME columns are naive and hold values in the
    # connection's time zone (UTC unless DATABASES[...]["TIME_ZONE"] says otherwise).

    def date_extract_sql(self, lookup_type: str, sql: str, params: Any) -> tuple[str, Any]:
        if lookup_type in _EXTRACT_UNITS:
            return f"EXTRACT({_EXTRACT_UNITS[lookup_type]} FROM {sql})", params
        if lookup_type == "week_day":
            # DAYOFWEEK() returns 1-7 with Sunday as 1, as Django expects.
            return f"DAYOFWEEK({sql})", params
        if lookup_type == "iso_week_day":
            # WEEKDAY() returns 0-6 with Monday as 0.
            return f"WEEKDAY({sql}) + 1", params
        if lookup_type == "quarter":
            return f"QUARTER({sql})", params
        if lookup_type in ("week", "iso_year"):
            # ISO 8601 weeks belong to the year of their Thursday. CUBRID's WEEK(x, 3)
            # numbers some late-December days 53 instead of 1, so compute from Thursday.
            thursday = f"ADDDATE({sql}, 3 - WEEKDAY({sql}))"
            if lookup_type == "week":
                return f"(DAYOFYEAR({thursday}) - 1) DIV 7 + 1", (*params, *params)
            return f"YEAR({thursday})", (*params, *params)
        raise ValueError(f"Invalid lookup type: {lookup_type!r}")

    def date_trunc_sql(
        self, lookup_type: str, sql: str, params: Any, tzname: str | None = None
    ) -> tuple[str, Any]:
        sql, params = self._convert_sql_to_tz(sql, params, tzname)
        if lookup_type in _TRUNC_FORMATS:
            return f"TRUNC({sql}, '{_TRUNC_FORMATS[lookup_type]}')", params
        if lookup_type == "week":
            return f"ADDDATE(CAST({sql} AS DATE), -WEEKDAY({sql}))", (*params, *params)
        raise ValueError(f"Invalid lookup type: {lookup_type!r}")

    def datetime_cast_date_sql(self, sql: str, params: Any, tzname: str | None) -> tuple[str, Any]:
        sql, params = self._convert_sql_to_tz(sql, params, tzname)
        return f"CAST({sql} AS DATE)", params

    def datetime_cast_time_sql(self, sql: str, params: Any, tzname: str | None) -> tuple[str, Any]:
        sql, params = self._convert_sql_to_tz(sql, params, tzname)
        return f"CAST({sql} AS TIME)", params

    def datetime_extract_sql(
        self, lookup_type: str, sql: str, params: Any, tzname: str | None
    ) -> tuple[str, Any]:
        sql, params = self._convert_sql_to_tz(sql, params, tzname)
        return self.date_extract_sql(lookup_type, sql, params)

    # django-stubs 5.2.9 declares ``-> str``; Django unpacks an (sql, params) pair from
    # this method, like the other *_sql methods above.
    def datetime_trunc_sql(  # type: ignore[override]
        self, lookup_type: str, sql: str, params: Any, tzname: str | None
    ) -> tuple[str, Any]:
        sql, params = self._convert_sql_to_tz(sql, params, tzname)
        if lookup_type in _DATETIME_FORMATS:
            return (
                f"CAST(DATE_FORMAT({sql}, %s) AS DATETIME)",
                (*params, _DATETIME_FORMATS[lookup_type]),
            )
        date_sql, date_params = self.date_trunc_sql(lookup_type, sql, params)
        return f"CAST({date_sql} AS DATETIME)", date_params

    # django-stubs 5.2.9 declares ``-> str``; see datetime_trunc_sql.
    def time_trunc_sql(  # type: ignore[override]
        self, lookup_type: str, sql: str, params: Any, tzname: str | None = None
    ) -> tuple[str, Any]:
        # Django passes tzname only when truncating a DateTimeField to a TimeField.
        sql, params = self._convert_sql_to_tz(sql, params, tzname)
        if lookup_type in _TIME_FORMATS:
            return f"CAST(TIME_FORMAT({sql}, %s) AS TIME)", (*params, _TIME_FORMATS[lookup_type])
        raise ValueError(f"Invalid lookup type: {lookup_type!r}")

    def _convert_sql_to_tz(self, sql: str, params: Any, tzname: str | None) -> tuple[str, Any]:
        """Convert a naive DATETIME from the connection's time zone to ``tzname``."""
        if tzname and settings.USE_TZ and self.connection.timezone_name != tzname:
            # NEW_TIME accepts region names (with daylight saving time) and +hh:mm offsets.
            name, sign, offset = split_tzname_delta(tzname)
            target = f"{sign}{offset}" if offset else name
            return f"NEW_TIME({sql}, %s, %s)", (
                *params,
                self.connection.timezone_name,
                target,
            )
        return sql, params


def cascade_tables(tables: Sequence[str], edges: Sequence[tuple[str, str]]) -> list[str]:
    """Tables outside ``tables`` that reference them, directly or through each other.

    ``edges`` holds (referencing table, referenced table) pairs in the catalog's lower
    case. Returns the extra tables by name, in catalog spelling.
    """
    reached = {table.lower() for table in tables}
    extra: set[str] = set()
    pending = list(reached)
    while pending:
        target = pending.pop()
        for table, referenced in edges:
            if referenced == target and table not in reached:
                reached.add(table)
                extra.add(table)
                pending.append(table)
    return sorted(extra)


def flush_order(
    tables: Sequence[str], keys: Sequence[tuple[str, str, str, bool]]
) -> tuple[list[str], list[tuple[str, str]]]:
    """Order tables so referencing tables are emptied before the tables they reference.

    ``keys`` holds (table, column, referenced table, nullable) for foreign keys among
    ``tables``. Returns the delete order and the nullable (table, column) pairs to set
    to NULL first: keys that reference their own table, and keys among tables that
    reference each other in a cycle. A cycle of NOT NULL keys can't be flushed with
    plain DELETE statements; those tables come last, by name.
    """
    to_clear = {
        (table, column) for table, column, target, nullable in keys if table == target and nullable
    }
    edges = [(table, column, target, nullable) for table, column, target, nullable in keys]
    order: list[str] = []
    remaining = set(tables)
    while remaining:
        live = [
            (table, target)
            for table, column, target, _ in edges
            if table != target and (table, column) not in to_clear
        ]
        ready = sorted(
            t
            for t in remaining
            if not any(target == t and table in remaining for table, target in live)
        )
        if ready:
            order.extend(ready)
            remaining.difference_update(ready)
            continue
        # Every remaining table is referenced from another remaining table: break the
        # cycle by clearing the nullable keys among them, or give up if there are none.
        breakable = {
            (table, column)
            for table, column, target, nullable in edges
            if nullable and table in remaining and target in remaining
        } - to_clear
        if not breakable:
            order.extend(sorted(remaining))
            break
        to_clear |= breakable
    return order, sorted(to_clear)
