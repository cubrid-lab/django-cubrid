from django.db.backends.base.features import BaseDatabaseFeatures


class DatabaseFeatures(BaseDatabaseFeatures):
    minimum_database_version = (11, 4)
    can_rollback_ddl = False
    supports_transactions = True
    supports_sequence_reset = False
    can_introspect_default = False
    can_introspect_foreign_keys = False
    # CUBRID 11.4 supports SAVEPOINT and ROLLBACK TO SAVEPOINT but not RELEASE SAVEPOINT,
    # so savepoints stay open until the transaction ends.
    uses_savepoints = True
    can_release_savepoints = False
    supports_default_keyword_in_insert = False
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
