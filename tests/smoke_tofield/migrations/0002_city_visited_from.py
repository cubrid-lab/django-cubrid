from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_tofield", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="city",
            name="visited_from",
            field=models.ForeignKey(
                null=True,
                on_delete=models.SET_NULL,
                related_name="visitors",
                to="smoke_tofield.country",
                to_field="code",
            ),
        ),
    ]
