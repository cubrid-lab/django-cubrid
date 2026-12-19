from __future__ import annotations

from typing import Any

from django.core import checks
from django.db.backends.base.validation import BaseDatabaseValidation
from django.db.models import Field

from .schema import references_non_primary_key


class DatabaseValidation(BaseDatabaseValidation):
    def check_field(self, field: Field[Any, Any], **kwargs: Any) -> list[checks.CheckMessage]:
        errors: list[checks.CheckMessage] = super().check_field(field, **kwargs)
        if references_non_primary_key(field):
            target = field.target_field  # type: ignore[attr-defined]
            errors.append(
                checks.Warning(
                    f"CUBRID can't create a foreign key constraint that references "
                    f"'{target.model._meta.label}.{target.name}', which isn't the "
                    "primary key; the column gets an index but no database constraint.",
                    hint=(
                        "Point the ForeignKey at the primary key, or set "
                        "db_constraint=False to acknowledge that the database won't "
                        "enforce this relation."
                    ),
                    obj=field,
                    id="cubrid.W001",
                )
            )
        return errors
