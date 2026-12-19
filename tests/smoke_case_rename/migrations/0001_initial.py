from django.db import migrations, models


def label(db_column):
    return models.CharField(max_length=30, db_column=db_column, db_index=True)


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    # One migration, so the index and the foreign key stay deferred across the renames.
    operations = [
        migrations.CreateModel(
            name="Rack",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("label", label("label")),
            ],
            options={"db_table": "Foo"},
        ),
        migrations.CreateModel(
            name="Slot",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "rack",
                    models.ForeignKey(on_delete=models.CASCADE, to="smoke_case_rename.rack"),
                ),
            ],
        ),
        migrations.AlterModelTable(name="rack", table="foo"),
        migrations.AlterModelTable(name="rack", table="Bar"),
        migrations.AlterField(model_name="rack", name="label", field=label("LABEL")),
        migrations.AlterField(model_name="rack", name="label", field=label("title")),
    ]
