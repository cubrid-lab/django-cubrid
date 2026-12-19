from django.db import NotSupportedError
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


class DatabaseSchemaEditor(BaseDatabaseSchemaEditor):
    sql_delete_table = "DROP TABLE %(table)s"

    def column_sql(self, model, field, include_default=False):
        definition, params = super().column_sql(model, field, include_default)
        if definition is None and field.concrete:
            raise NotSupportedError(f"CUBRID has no mapping for {field.get_internal_type()}.")
        return definition, params

    def quote_value(self, value):
        if value is None:
            return "NULL"
        if isinstance(value, (int, float)):
            return str(int(value) if isinstance(value, bool) else value)
        return "'" + str(value).replace("'", "''") + "'"
