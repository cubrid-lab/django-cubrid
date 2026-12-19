from __future__ import annotations

import copy
from collections.abc import Collection, Sequence
from typing import Any

from django.core.exceptions import FieldDoesNotExist
from django.db import NotSupportedError
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.backends.ddl_references import Statement
from django.db.models import Field, ForeignKey, Index, Model

from .introspection import fold_identifier


def references_non_primary_key(field: Field[Any, Any]) -> bool:
    """Whether field is a foreign key with a database constraint that CUBRID rejects.

    CUBRID 11.4 accepts a FOREIGN KEY only when it references the parent table's
    primary key ("The foreign key ... does not include the primary key member"), in
    every form: inline in CREATE TABLE, as a table constraint, and in ALTER TABLE ...
    ADD CONSTRAINT, whether the target column is UNIQUE or has a unique index. So a
    ForeignKey(to_field=...) that points at another column gets its column and index
    but no database constraint, as with db_constraint=False.
    """
    # django-stubs 5.2.9 doesn't declare ForeignKey.db_constraint.
    if not isinstance(field, ForeignKey) or not getattr(field, "db_constraint", True):
        return False
    related_model: Any = field.remote_field.model
    if isinstance(related_model, str):
        # Not resolved yet; Django resolves relations before it runs checks or DDL.
        return False
    try:
        target = field.target_field
    except FieldDoesNotExist:
        # A to_field that doesn't exist; Django's own checks report it (fields.E312).
        return False
    return not bool(target.primary_key)


def _has_constraint(field: Field[Any, Any]) -> bool:
    """Whether the schema editor creates a database constraint for field."""
    return (
        isinstance(field, ForeignKey)
        and bool(getattr(field, "db_constraint", True))
        and not references_non_primary_key(field)
    )


class SkippedForeignKey(Statement):
    """Stands in for a foreign key constraint that CUBRID can't create.

    The schema editor queues and executes statements from several places (CREATE
    TABLE, ADD COLUMN, AlterField, rebuilding keys that point at an altered column);
    execute() skips this one.
    """

    def __init__(self) -> None:
        super().__init__("")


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
        # A many-to-many field has no column; Django skips it (an explicit through
        # model's table is created by its own migration operation).
        if column[0] is None and field.concrete and not field.many_to_many:
            raise NotSupportedError(f"CUBRID has no mapping for {field.get_internal_type()}.")
        return column

    def alter_db_table(self, model: type[Model], old_db_table: str, new_db_table: str) -> None:
        if old_db_table == new_db_table:
            return
        # Django's ignores_table_name_case check compares with str.lower(), but CUBRID
        # folds only ASCII letters: "Èabc" and "èabc" are two tables. A rename that only
        # changes ASCII case is the same table, so it needs no SQL, but the deferred
        # statements still move to the new spelling: Django matches references by exact
        # string, and a later rename in the same migration starts from this one.
        if fold_identifier(old_db_table) != fold_identifier(new_db_table):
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

    def execute(self, sql: Statement | str, params: Sequence[Any] | None = ()) -> None:
        if isinstance(sql, SkippedForeignKey):
            return
        super().execute(sql, params)

    def _create_fk_sql(self, model: type[Model], field: Any, suffix: str) -> Statement:
        if references_non_primary_key(field):
            return SkippedForeignKey()
        statement: Statement = super()._create_fk_sql(model, field, suffix)  # type: ignore[misc]
        return statement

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
        case_only_rename = old_field.column != new_field.column and (
            fold_identifier(old_field.column) == fold_identifier(new_field.column)
        )
        if case_only_rename:
            # CUBRID stores identifiers in lower case and rejects renaming a column to
            # its own name in another case ("has already been used"); it is the same
            # column, so alter everything else and keep the name.
            renamed_column = new_field.column
            new_field = copy.copy(new_field)
            new_field.column = old_field.column
        # Django creates a foreign key in AlterField only when it dropped one or the
        # old field had none (no relation or db_constraint=False). A key to a column
        # other than the primary key has db_constraint=True but no constraint in the
        # database, so moving it to the primary key needs the constraint created here,
        # and moving it away needs the index that the dropped constraint provided.
        gains_constraint = (
            isinstance(old_field, ForeignKey)
            and bool(getattr(old_field, "db_constraint", True))
            and references_non_primary_key(old_field)
            and _has_constraint(new_field)
        )
        loses_constraint = _has_constraint(old_field) and references_non_primary_key(new_field)
        if gains_constraint and self._field_should_be_indexed(model, old_field):
            # The constraint brings its own index, as when the table is created.
            meta_index_names = {index.name for index in model._meta.indexes}
            for index_name in self._constraint_names(
                model,
                [old_field.column],
                index=True,
                type_=Index.suffix,
                exclude=meta_index_names,
            ):
                self.execute(self._delete_index_sql(model, index_name))  # type: ignore[attr-defined]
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
        if case_only_rename:
            # Move deferred references to the new spelling, as a real rename does, so
            # that a later rename in the same migration finds them.
            for sql in self.deferred_sql:
                if isinstance(sql, Statement):
                    sql.rename_column_references(
                        model._meta.db_table, old_field.column, renamed_column
                    )
        if gains_constraint:
            self.execute(self._create_fk_sql(model, new_field, "_fk_%(to_table)s_%(to_column)s"))
        if (
            loses_constraint
            and old_field.db_index  # type: ignore[attr-defined]
            and not old_field.unique
            and self._field_should_be_indexed(model, new_field)
        ):
            # Django adds an index only when db_index or unique changed; dropping the
            # constraint dropped the index that came with it.
            self.execute(self._create_index_sql(model, fields=[new_field]))  # type: ignore[attr-defined]

    def _constraint_names(
        self,
        model: type[Model],
        column_names: Sequence[str] | None = None,
        unique: bool | None = None,
        primary_key: bool | None = None,
        index: bool | None = None,
        foreign_key: bool | None = None,
        check: bool | None = None,
        type_: str | None = None,
        exclude: Collection[str] | None = None,
    ) -> list[str]:
        # Django excludes names as written (Meta.indexes and Meta.constraints names when
        # it looks for the index of db_index=True, for example), but CUBRID reports them
        # with ASCII letters in lower case: "Book_Title_Idx" reads back as
        # "book_title_idx". Compare them as CUBRID stores them.
        names: list[str] = super()._constraint_names(  # type: ignore[misc]
            model, column_names, unique, primary_key, index, foreign_key, check, type_
        )
        if not exclude:
            return names
        excluded = {fold_identifier(name) for name in exclude}
        return [name for name in names if fold_identifier(name) not in excluded]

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
        if (
            field.get_internal_type() == "ForeignKey"
            and field.db_constraint  # type: ignore[attr-defined]
            and not references_non_primary_key(field)
        ):
            return False
        return True
