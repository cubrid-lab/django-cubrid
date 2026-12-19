from __future__ import annotations

import copy
from typing import Any

from django.db import NotSupportedError
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.backends.ddl_references import Statement
from django.db.models import Field, Model

from .introspection import fold_identifier


class DatabaseSchemaEditor(BaseDatabaseSchemaEditor):
    # CUBRID 11.4 DDL, checked against the server:
    # - DROP TABLE takes CASCADE CONSTRAINTS (not CASCADE) to drop referencing keys.
    # - DROP COLUMN takes no CASCADE.
    # - MODIFY <column> <type> keeps the column's nullability and default;
    #   "MODIFY ... NULL" is rejected when the column is already nullable, so the type
    #   change and the nullability change stay separate statements, as Django issues them.
    # - DROP INDEX needs the table name.
    # - There is no DROP DEFAULT, and SET DEFAULT NULL is rejected on NOT NULL columns.
    sql_delete_table = "DROP TABLE %(table)s CASCADE CONSTRAINTS"
    sql_delete_column = "ALTER TABLE %(table)s DROP COLUMN %(column)s"
    sql_alter_column_type = "MODIFY %(column)s %(type)s%(collation)s"
    sql_alter_column_null = "MODIFY %(column)s %(type)s NULL"
    sql_alter_column_not_null = "MODIFY %(column)s %(type)s NOT NULL"
    sql_alter_column_no_default_null = "ALTER COLUMN %(column)s SET DEFAULT NULL"
    sql_delete_index = "DROP INDEX %(name)s ON %(table)s"

    def column_sql(
        self, model: type[Model], field: Field[Any, Any], include_default: bool = False
    ) -> tuple[None, None] | tuple[str, list[Any]]:
        column = super().column_sql(model, field, include_default)
        if column[0] is None and field.concrete:
            raise NotSupportedError(f"CUBRID has no mapping for {field.get_internal_type()}.")
        return column

    def alter_db_table(self, model: type[Model], old_db_table: str, new_db_table: str) -> None:
        # Django's ignores_table_name_case check compares with str.lower(), but CUBRID
        # folds only ASCII letters: "Èabc" and "èabc" are two tables.
        if fold_identifier(old_db_table) == fold_identifier(new_db_table):
            return
        self.execute(
            self.sql_rename_table
            % {
                "old_table": self.quote_name(old_db_table),
                "new_table": self.quote_name(new_db_table),
            }
        )
        for sql in self.deferred_sql:
            if isinstance(sql, Statement):
                sql.rename_table_references(old_db_table, new_db_table)

    def _alter_field(
        self,
        model: type[Model],
        old_field: Field[Any, Any],
        new_field: Field[Any, Any],
        old_type: str,
        new_type: str,
        old_db_params: dict[str, Any],
        new_db_params: dict[str, Any],
        strict: bool = False,
    ) -> None:
        if old_field.column != new_field.column and (
            fold_identifier(old_field.column) == fold_identifier(new_field.column)
        ):
            # CUBRID stores identifiers in lower case and rejects renaming a column to
            # its own name in another case ("has already been used"); it is the same
            # column, so alter everything else and keep the name.
            new_field = copy.copy(new_field)
            new_field.column = old_field.column
        super()._alter_field(  # type: ignore[misc]
            model,
            old_field,
            new_field,
            old_type,
            new_type,
            old_db_params,
            new_db_params,
            strict,
        )

    def quote_value(self, value: Any) -> str:
        if value is None:
            return "NULL"
        if isinstance(value, (int, float)):
            return str(int(value) if isinstance(value, bool) else value)
        if isinstance(value, (bytes, bytearray, memoryview)):
            return "X'" + bytes(value).hex() + "'"
        return "'" + str(value).replace("'", "''") + "'"

    def prepare_default(self, value: Any) -> str:
        # DatabaseFeatures.requires_literal_defaults: CUBRID DDL takes no parameters.
        return self.quote_value(value)

    def _alter_column_default_sql(
        self,
        model: type[Model],
        old_field: Field[Any, Any] | None,
        new_field: Field[Any, Any],
        drop: bool = False,
    ) -> tuple[str, list[Any]]:
        if drop and not new_field.null:
            # CUBRID can't remove a default from a NOT NULL column. Django only sets one
            # temporarily to fill existing rows (it sends every value explicitly on
            # insert), so leave that default in place by setting it again.
            return self._alter_column_default_sql(model, old_field, new_field, drop=False)
        # django-stubs 5.2.9 doesn't declare the schema editor's private hooks.
        sql: tuple[str, list[Any]] = super()._alter_column_default_sql(  # type: ignore[misc]
            model, old_field, new_field, drop
        )
        return sql

    def _field_should_be_indexed(self, model: type[Model], field: Field[Any, Any]) -> bool:
        if not super()._field_should_be_indexed(model, field):  # type: ignore[misc]
            return False
        # CUBRID creates an index for every foreign key constraint, so a separate index
        # is only needed when the constraint itself isn't created.
        if field.get_internal_type() == "ForeignKey" and field.db_constraint:  # type: ignore[attr-defined]
            return False
        return True
