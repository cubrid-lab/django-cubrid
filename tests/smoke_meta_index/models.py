"""A field with db_index=True and an explicit mixed-case Meta.indexes index on it.

CUBRID stores index names in lower case, so "Book_Title_Idx" reads back as
"book_title_idx".
"""

from django.db import models


class Book(models.Model):
    title = models.CharField(max_length=60)

    class Meta:
        indexes = [models.Index(fields=["-title"], name="Book_Title_Idx")]
