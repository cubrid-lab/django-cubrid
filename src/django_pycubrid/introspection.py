from __future__ import annotations

from typing import cast

from django.db.backends.base.introspection import BaseDatabaseIntrospection, TableInfo
from django.db.backends.utils import CursorWrapper


class DatabaseIntrospection(BaseDatabaseIntrospection):
    def get_table_list(self, cursor: CursorWrapper | None) -> list[TableInfo]:
        # The base signature allows None, but Django always passes an open cursor
        # (BaseDatabaseIntrospection.table_names opens one when given none).
        cursor = cast(CursorWrapper, cursor)
        cursor.execute("SELECT class_name, class_type FROM db_class WHERE is_system_class = 'NO'")
        return [
            TableInfo(name, "v" if kind == "VCLASS" else "t") for name, kind in cursor.fetchall()
        ]
