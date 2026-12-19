from django.db.backends.base.operations import BaseDatabaseOperations
from django.utils import timezone


class DatabaseOperations(BaseDatabaseOperations):
    def quote_name(self, name):
        if name.startswith('"') and name.endswith('"'):
            return name
        return '"' + name.replace('"', '""') + '"'

    def no_limit_value(self):
        return 2**63 - 1

    def adapt_datetimefield_value(self, value):
        if value is not None and timezone.is_aware(value):
            return timezone.make_naive(value, self.connection.timezone)
        return value

    def get_db_converters(self, expression):
        converters = super().get_db_converters(expression)
        if expression.output_field.get_internal_type() == "DateTimeField":
            converters.append(self.convert_datetimefield_value)
        if expression.output_field.get_internal_type() == "BooleanField":
            converters.append(self.convert_booleanfield_value)
        return converters

    def convert_datetimefield_value(self, value, expression, connection):
        if value is not None and connection.timezone and timezone.is_naive(value):
            return timezone.make_aware(value, connection.timezone)
        return value

    def convert_booleanfield_value(self, value, expression, connection):
        return None if value is None else bool(value)
