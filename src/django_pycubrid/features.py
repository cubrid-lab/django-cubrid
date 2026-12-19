from django.db.backends.base.features import BaseDatabaseFeatures
from django.db.utils import InterfaceError


class DatabaseFeatures(BaseDatabaseFeatures):
    minimum_database_version = (11, 4)
    can_rollback_ddl = False
    supports_transactions = True
    supports_sequence_reset = False
    can_introspect_default = False
    can_introspect_foreign_keys = True
    # CUBRID stores identifiers in lower case; quoted identifiers are case-insensitive.
    ignores_table_name_case = True
    # CUBRID creates an index for each foreign key constraint.
    indexes_foreign_keys = True
    # DDL statements take no parameters, so defaults are written as literals.
    requires_literal_defaults = True
    # Filtered and function-based indexes exist in CUBRID but aren't verified yet.
    supports_partial_indexes = False
    supports_expression_indexes = False
    # CUBRID 11.4 supports SAVEPOINT and ROLLBACK TO SAVEPOINT but not RELEASE SAVEPOINT,
    # so savepoints stay open until the transaction ends.
    uses_savepoints = True
    can_release_savepoints = False
    supports_default_keyword_in_insert = False
    # The cursor adapter takes positional %s parameters only; a mapping of named
    # parameters raises NotSupportedError.
    supports_paramstyle_pyformat = False
    # pycubrid raises InterfaceError ("Cursor is closed") for a closed cursor, as
    # psycopg does. django-stubs 5.2.9 types this attribute as a DatabaseError subclass.
    closed_cursor_error_class = InterfaceError  # type: ignore[assignment]
    # SELECT without FROM can't take a WHERE clause; db_root is CUBRID's one-row table.
    bare_select_suffix = " FROM db_root"
    # CUBRID 11.4 parses CHECK constraints but doesn't enforce them: a row that violates
    # one is stored. Declaring no support makes Django warn instead of pretending.
    supports_column_check_constraints = False
    supports_table_check_constraints = False
    can_introspect_check_constraints = False
    supports_timezones = False
    supports_json_field = False
    supports_over_clause = False
    supports_select_intersection = False
    supports_select_difference = False
    # INSERT has no ON CONFLICT/IGNORE form here, so bulk_create(ignore_conflicts=True)
    # would raise; with this off, many-to-many add() skips rows that already exist.
    supports_ignore_conflicts = False
    # EXISTS(...) can't be selected or compared as a value, so Django wraps it in
    # CASE WHEN, as it does for Oracle.
    supports_boolean_expr_in_select_clause = False
    # DurationField is stored as BIGINT microseconds.
    introspected_field_types = {
        **BaseDatabaseFeatures.introspected_field_types,
        "DurationField": "BigIntegerField",
    }

    # Django's own test suite (tests/runtests.py) reads these two attributes when it
    # runs against this backend; .github/workflows/ci.yml runs the modules listed in
    # tests/upstream/modules.txt. A listed test that starts passing fails the run as an
    # unexpected success, so the lists stay exact. Grouped by cause:
    django_test_expected_failures = {
        # CUBRID DATETIME keeps milliseconds, not microseconds.
        "basic.tests.ModelTest.test_microsecond_precision",
        "basic.tests.ModelRefreshTests.test_refresh_unsaved",
        "basic.tests.ModelRefreshTests.test_refresh_with_related",
        # EXISTS(...) compared with = is rejected ("' exists ' operator is not defined
        # on type integer").
        "lookup.tests.LookupTests.test_exact_exists",
        "lookup.tests.LookupQueryingTests.test_filter_exists_lhs",
        # CUBRID's REGEXP has no backreferences.
        "lookup.tests.LookupTests.test_regex_backreferencing",
        # ORDER BY a cast constant is rejected ("invalid use of cast").
        "ordering.tests.OrderingTests.test_order_by_constant_value",
        # CUBRID's string form of DATETIME isn't ISO 8601, so LIKE '2005%' finds nothing.
        "lookup.tests.LookupTests.test_lookup_date_as_str",
        # These read SQL from connection.queries, and last_executed_query() doesn't
        # interpolate parameters yet.
        "lookup.tests.LookupTests.test_in_ignore_none",
        "lookup.tests.LookupTests.test_in_ignore_none_with_unhashable_items",
        "lookup.tests.LookupTests.test_lookup_direct_value_rhs_unwrapped",
        "get_or_create.tests.UpdateOrCreateTests."
        "test_update_only_defaults_and_pre_save_fields_when_local_fields",
        # A foreign key's index is reported as the foreign key constraint, not as a
        # separate index entry.
        "introspection.tests.IntrospectionTests.test_get_constraints_indexes_orders",
        # Arithmetic between DateTimeFields, and Coalesce of a Python date or time
        # with a column, aren't implemented yet.
        "aggregation.tests.AggregateTestCase.test_aggregation_default_using_duration_from_database",
        "aggregation.tests.AggregateTestCase.test_aggregation_default_using_date_from_python",
        "aggregation.tests.AggregateTestCase.test_aggregation_default_using_time_from_python",
    }
