from django.db.backends.base.introspection import BaseDatabaseIntrospection, TableInfo


class DatabaseIntrospection(BaseDatabaseIntrospection):
    def get_table_list(self, cursor):
        cursor.execute("SELECT class_name, class_type FROM db_class WHERE is_system_class = 'NO'")
        return [
            TableInfo(name, "v" if kind == "VCLASS" else "t") for name, kind in cursor.fetchall()
        ]
