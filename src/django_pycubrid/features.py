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
    # CASE WHEN, as it does for Oracle; operations.lookup_as_cubrid does the same for
    # conditions compared in a lookup.
    supports_boolean_expr_in_select_clause = False
    # DurationField is stored as BIGINT microseconds; DatabaseOperations.subtract_temporals()
    # returns microseconds for DateTimeField, DateField and TimeField differences.
    supports_temporal_subtraction = True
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
        # CUBRID's REGEXP has no backreferences.
        "lookup.tests.LookupTests.test_regex_backreferencing",
        # ORDER BY a cast constant is rejected ("invalid use of cast").
        "ordering.tests.OrderingTests.test_order_by_constant_value",
        # CUBRID's string form of DATETIME isn't ISO 8601, so LIKE '2005%' finds nothing.
        "lookup.tests.LookupTests.test_lookup_date_as_str",
        # A foreign key's index is reported as the foreign key constraint, not as a
        # separate index entry.
        "introspection.tests.IntrospectionTests.test_get_constraints_indexes_orders",
        # CUBRID checks foreign keys on every statement and can neither defer nor
        # disable them (it has no foreign_key_checks-style setting), so
        # constraint_checks_disabled() can't let a row point at a missing one, and
        # deserialize_db_from_string() can't load rows that reference each other.
        "backends.tests.FkConstraintsTests.test_check_constraints",
        "backends.tests.FkConstraintsTests.test_check_constraints_sql_keywords",
        "backends.tests.FkConstraintsTests.test_disable_constraint_checks_context_manager",
        "backends.tests.FkConstraintsTests.test_disable_constraint_checks_manually",
        "backends.base.test_creation.TestDeserializeDbFromString.test_circular_reference",
        "backends.base.test_creation.TestDeserializeDbFromString."
        "test_circular_reference_with_natural_key",
        "backends.base.test_creation.TestDeserializeDbFromString.test_self_reference",
    }
