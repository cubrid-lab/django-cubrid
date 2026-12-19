from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Book",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("title", models.CharField(max_length=60, db_index=True)),
            ],
            options={
                "indexes": [models.Index(fields=["-title"], name="Book_Title_Idx")],
            },
        ),
    ]
