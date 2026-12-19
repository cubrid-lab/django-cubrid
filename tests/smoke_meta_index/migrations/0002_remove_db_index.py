from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_meta_index", "0001_initial")]

    operations = [
        migrations.AlterField(
            model_name="book",
            name="title",
            field=models.CharField(max_length=60),
        ),
    ]
