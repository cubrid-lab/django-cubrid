import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Schema operations applied to tables that already hold rows (see live_smoke.py)."""

    dependencies = [("smoke_app", "0004_author_book")]
    operations = [
        # NOT NULL column with a default, added to a table with rows.
        migrations.AddField("book", "isbn", models.CharField(max_length=20, default="")),
        migrations.AddField("book", "rating", models.SmallIntegerField(null=True)),
        # Type change plus NULL -> NOT NULL with a default for existing NULLs.
        migrations.AlterField("book", "pages", models.BigIntegerField(default=0)),
        migrations.AlterField("author", "name", models.CharField(max_length=120)),
        migrations.RenameField("book", "title", "headline"),
        migrations.AddIndex(
            "book", models.Index(fields=["headline", "-pages"], name="book_headline_idx")
        ),
        migrations.AddConstraint(
            "book",
            models.UniqueConstraint(
                fields=["author", "headline"], name="book_author_headline_uniq"
            ),
        ),
        migrations.AlterField("book", "rating", models.SmallIntegerField(null=True, db_index=True)),
        migrations.RemoveField("book", "rating"),
        migrations.RenameModel("Author", "Writer"),
        migrations.AddField(
            "book",
            "editor",
            models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="edited_books",
                to="smoke_app.writer",
            ),
        ),
    ]
