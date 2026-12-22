from __future__ import annotations

import string
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from django.db.backends.base.introspection import BaseDatabaseIntrospection, TableInfo
from django.db.backends.utils import CursorWrapper
from django.db.models import Index
from pycubrid.constants import CCISchemaType

if TYPE_CHECKING:
    from pycubrid.connection import Connection as DriverConnection

    from .base import DatabaseWrapper


class FieldInfo(NamedTuple):
    """Django's FieldInfo fields plus whether the column has an AUTO_INCREMENT serial."""

    name: str
    type_code: str
    display_size: int | None
    internal_size: int | None
    precision: int | None
    scale: int | None
    null_ok: bool
    default: str | None
    collation: str | None
    is_autofield: bool


# VARCHAR(1073741823) is CUBRID's largest string and the column type of TextField.
_TEXT_LENGTH = 1073741823


def _owner(name: str) -> str | None:
    """The owner of an owner.table name, folded, or None when it isn't qualified."""
    owner, dot, _ = name.rpartition(".")
    return fold_identifier(owner) if dot else None


def _unqualified(name: str) -> str:
    """Catalog results name tables as owner.table; Django uses the bare name."""
    return name.rsplit(".", 1)[-1]


_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def fold_identifier(name: str) -> str:
    """name as CUBRID stores an identifier: ASCII letters in lower case.

    CUBRID folds only A-Z; other letters keep their case ("ÈABC" is stored as
    "Èabc"), so str.lower() would look up the wrong name.
    """
    return name.translate(_ASCII_LOWER)


class DatabaseIntrospection(BaseDatabaseIntrospection):
    # Keys are db_attribute.data_type values.
    data_types_reverse = {
        "SHORT": "SmallIntegerField",
        "SMALLINT": "SmallIntegerField",
        "INTEGER": "IntegerField",
        "BIGINT": "BigIntegerField",
        "NUMERIC": "DecimalField",
        "FLOAT": "FloatField",
        "DOUBLE": "FloatField",
        "CHAR": "CharField",
        "STRING": "CharField",
        "VARCHAR": "CharField",
        "DATE": "DateField",
        "TIME": "TimeField",
        "DATETIME": "DateTimeField",
        "TIMESTAMP": "DateTimeField",
        "VARBIT": "BinaryField",
        "BIT": "BinaryField",
        "BLOB": "BinaryField",
        "CLOB": "TextField",
    }

    def identifier_converter(self, name: str) -> str:
        # CUBRID stores identifiers in lower case, and quoted identifiers are
        # case-insensitive, so the catalog reports "MixedCase" as "mixedcase".
        return fold_identifier(name)

    def get_field_type(self, data_type: Any, description: Any) -> str:
        if description.is_autofield:
            # db_attribute reports SMALLINT columns as "SHORT".
            return {"SHORT": "SmallAutoField", "BIGINT": "BigAutoField"}.get(data_type, "AutoField")
        field_type: str = super().get_field_type(data_type, description)
        if field_type == "CharField" and description.internal_size == _TEXT_LENGTH:
            return "TextField"
        return field_type

    def get_table_list(self, cursor: CursorWrapper | None) -> list[TableInfo]:
        # The base signature allows None, but Django always passes an open cursor
        # (BaseDatabaseIntrospection.table_names opens one when given none).
        cursor = cast(CursorWrapper, cursor)
        # The catalog shows every owner's tables to DBA; unqualified names in SQL resolve
        # to the connected user's own tables, so list only those.
        cursor.execute(
            "SELECT class_name, class_type FROM db_class "
            "WHERE is_system_class = 'NO' AND owner_name = CURRENT_USER"
        )
        return [
            TableInfo(name, "v" if kind == "VCLASS" else "t") for name, kind in cursor.fetchall()
        ]

    def get_table_description(  # type: ignore[override]
        self, cursor: CursorWrapper, table_name: str
    ) -> list[FieldInfo]:
        autofields = {row["column"] for row in self.get_sequences(cursor, table_name)}
        # Report a column's collation only when it differs from the database default,
        # so inspectdb adds db_collation only where a column chose its own.
        cursor.execute("SELECT COLLATION('')")
        (default_collation,) = cursor.fetchone()
        cursor.execute(
            "SELECT attr_name, data_type, prec, scale, is_nullable, default_value, collation "
            "FROM db_attribute WHERE class_name = %s AND owner_name = CURRENT_USER "
            "AND attr_type = 'INSTANCE' ORDER BY def_order",
            [self.identifier_converter(table_name)],
        )
        description = []
        for name, data_type, precision, scale, nullable, default, collation in cursor.fetchall():
            is_string = data_type in ("CHAR", "STRING", "VARCHAR")
            description.append(
                FieldInfo(
                    name,
                    data_type,
                    precision if is_string else None,
                    precision,
                    precision,
                    scale,
                    nullable == "YES",
                    default,
                    None if collation in ("Not applicable", default_collation) else collation,
                    name in autofields,
                )
            )
        return description

    def get_sequences(
        self, cursor: CursorWrapper | None, table_name: str, table_fields: Any = ()
    ) -> list[dict[str, str]]:
        cursor = cast(CursorWrapper, cursor)
        # AUTO_INCREMENT columns own a serial named <table>_ai_<column>.
        cursor.execute(
            "SELECT attr_name FROM db_serial WHERE class_name = %s AND attr_name IS NOT NULL "
            "AND SUBSTRING_INDEX(unique_name, '.', 1) = LOWER(CURRENT_USER)",
            [self.identifier_converter(table_name)],
        )
        return [{"table": table_name, "column": column} for (column,) in cursor.fetchall()]

    def get_relations(
        self, cursor: CursorWrapper | None, table_name: str
    ) -> dict[str, tuple[str, str]]:
        # A Django model can't refer to another owner's table, so a key into one is
        # no relation; inspectdb then makes the column a plain field.
        return {
            column: (target_column, target_table)
            for _, column, target_table, target_column, other_owner in self._foreign_keys(
                table_name
            )
            if not other_owner
        }

    def get_constraints(
        self, cursor: CursorWrapper | None, table_name: str
    ) -> dict[str, dict[str, Any]]:
        # A foreign key over several columns has one schema info row per column, in
        # key order; keep them all. Read them first: they may run their own query,
        # which shouldn't come between the index query and its fetch.
        foreign_keys: dict[str, list[tuple[str, str, str]]] = {}
        for name, column, target_table, target_column, _ in self._foreign_keys(table_name):
            foreign_keys.setdefault(name, []).append((column, target_table, target_column))
        cursor = cast(CursorWrapper, cursor)
        cursor.execute(
            "SELECT i.index_name, i.is_unique, i.is_primary_key, i.is_foreign_key, "
            "k.key_attr_name, k.asc_desc "
            "FROM db_index i JOIN db_index_key k "
            "ON k.index_name = i.index_name AND k.class_name = i.class_name "
            "AND k.owner_name = i.owner_name "
            "WHERE i.class_name = %s AND i.owner_name = CURRENT_USER "
            "ORDER BY i.index_name, k.key_order",
            [self.identifier_converter(table_name)],
        )
        constraints: dict[str, dict[str, Any]] = {}
        foreign_indexes: set[str] = set()
        for name, unique, primary, foreign, column, order in cursor.fetchall():
            if name not in constraints:
                primary_key = primary == "YES"
                is_unique = unique == "YES"
                is_foreign = foreign == "YES"
                if is_foreign:
                    foreign_indexes.add(name)
                # Unique, primary key and foreign key constraints are backed by indexes
                # in CUBRID; Django treats only plain indexes as "index" entries.
                plain_index = not (primary_key or is_unique or is_foreign)
                constraints[name] = {
                    "columns": [],
                    "orders": [],
                    "primary_key": primary_key,
                    "unique": is_unique or primary_key,
                    "foreign_key": None,
                    "check": False,
                    "index": plain_index,
                    "type": Index.suffix if plain_index else None,
                    "definition": None,
                    "options": None,
                }
            constraints[name]["columns"].append(column)
            constraints[name]["orders"].append(order)
        for name, key in foreign_keys.items():
            info = constraints.get(name)
            if info is None or name not in foreign_indexes:
                continue
            # Like Django's PostgreSQL backend: every local column in key order, and the
            # referenced table with the column the first local column points at.
            orders = dict(zip(info["columns"], info["orders"], strict=False))
            info["columns"] = [column for column, _, _ in key]
            info["orders"] = [orders.get(column, "ASC") for column, _, _ in key]
            info["foreign_key"] = (key[0][1], key[0][2])
        return constraints

    def _foreign_key_edges(self) -> list[tuple[str, str]]:
        """(table, referenced table) in lower case for every foreign key of the user."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT class_name FROM db_index WHERE is_foreign_key = 'YES' "
                "AND owner_name = CURRENT_USER"
            )
            referencing = sorted(name.lower() for (name,) in cursor.fetchall())
            cursor.execute("SELECT CURRENT_USER")
            owner = fold_identifier(cursor.fetchone()[0])
        # A cascade empties every table on these edges, so keep only keys whose
        # referenced table belongs to the connected user too; another owner's
        # same-named table must never pull this user's tables into a flush.
        return sorted(
            {
                (table, _unqualified(target).lower())
                for table in referencing
                for target in self._referenced_tables(table)
                if _owner(target) in (None, owner)
            }
        )

    def _driver(self) -> DriverConnection:
        """The typed pycubrid connection, opened if needed, for catalog calls."""
        self.connection.ensure_connection()
        return cast("DatabaseWrapper", self.connection).driver

    def _referenced_tables(self, table_name: str) -> list[str]:
        """Referenced tables of table_name's foreign keys, owner-qualified when known."""
        driver = self._driver()
        packet = driver.get_schema_info(CCISchemaType.IMPORTED_KEYS, table_name)
        rows = driver.fetch_schema_info(packet)
        return [row[0] for row in rows if _unqualified(row[2]) == table_name]

    def _flush_foreign_keys(self, tables: Sequence[str]) -> list[tuple[str, str, str, bool]]:
        """(table, column, referenced table, column is nullable) for keys among tables."""
        if not tables:
            return []
        # The catalog stores names in lower case; report them as Django gave them.
        by_lower = {fold_identifier(table): table for table in tables}
        placeholders = ", ".join(["%s"] * len(by_lower))
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT class_name FROM db_index WHERE is_foreign_key = 'YES' "
                f"AND owner_name = CURRENT_USER AND class_name IN ({placeholders})",
                list(by_lower),
            )
            referencing = sorted(fold_identifier(name) for (name,) in cursor.fetchall())
            owner: str | None = None
            if referencing:
                cursor.execute("SELECT CURRENT_USER")
                owner = fold_identifier(cursor.fetchone()[0])
            # Only keys into the connected user's own tables order the deletes: a key
            # into another owner's same-named table is no dependency between the
            # flushed tables, and a false edge could close a cycle of NOT NULL keys.
            keys = [
                (table, fold_identifier(column), fold_identifier(_unqualified(target)))
                for table in referencing
                for column, target in self._foreign_key_targets(table)
                if _owner(target) in (None, owner)
                and fold_identifier(_unqualified(target)) in by_lower
            ]
            nullable: set[tuple[str, str]] = set()
            if keys:
                cursor.execute(
                    "SELECT class_name, attr_name FROM db_attribute "
                    f"WHERE owner_name = CURRENT_USER AND class_name IN ({placeholders}) "
                    "AND is_nullable = 'YES'",
                    list(by_lower),
                )
                nullable = {
                    (fold_identifier(table), fold_identifier(column))
                    for table, column in cursor.fetchall()
                }
        return [
            (by_lower[table], column, by_lower[target], (table, column) in nullable)
            for table, column, target in keys
        ]

    def _foreign_keys(self, table_name: str) -> list[tuple[str, str, str, str, bool]]:
        """(constraint name, column, referenced table, referenced column, other owner).

        The referenced table is the bare name, as Django names tables, unless it belongs
        to another owner than the referencing table: then it is owner.table, so it never
        names the connected user's table of the same name, and other owner is True.
        """
        keys = []
        current_owner: str | None = None
        for row in self._imported_key_rows(table_name):
            target, owner, local_owner = _unqualified(row[0]), _owner(row[0]), _owner(row[2])
            # The driver may name the referencing table without its owner, which is the
            # connected user's; a referenced table named without one counts as local.
            if owner is not None and local_owner is None:
                if current_owner is None:
                    current_owner = self._current_owner()
                local_owner = current_owner
            other_owner = owner is not None and owner != local_owner
            keys.append(
                (
                    row[7],
                    row[3],
                    f"{owner}.{target}" if other_owner else target,
                    row[1],
                    other_owner,
                )
            )
        return keys

    def _current_owner(self) -> str:
        """The connected user's name as the catalog stores owners."""
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT CURRENT_USER")
            return fold_identifier(cursor.fetchone()[0])

    def _foreign_key_targets(self, table_name: str) -> list[tuple[str, str]]:
        """(column, referenced table, owner-qualified when known) for each key column."""
        return [(row[3], row[0]) for row in self._imported_key_rows(table_name)]

    def _imported_key_rows(self, table_name: str) -> list[tuple[Any, ...]]:
        """The driver's IMPORTED_KEYS rows of table_name's keys, in key order."""
        driver = self._driver()
        table_name = self.identifier_converter(table_name)
        packet = driver.get_schema_info(CCISchemaType.IMPORTED_KEYS, table_name)
        rows = driver.fetch_schema_info(packet)
        # PKTABLE_NAME, PKCOLUMN_NAME, FKTABLE_NAME, FKCOLUMN_NAME, KEY_SEQ, UPDATE_RULE,
        # DELETE_RULE, FK_NAME, PK_NAME. Ordered by key name, then by KEY_SEQ, so the
        # columns of a multi-column key come in key order.
        return sorted(
            (row for row in rows if self.identifier_converter(_unqualified(row[2])) == table_name),
            key=lambda row: (row[7], int(row[4])),
        )
