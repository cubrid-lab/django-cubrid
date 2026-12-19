from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_relations", "0001_initial")]
    operations = [
        migrations.AddField(
            model_name="article",
            name="readers",
            field=models.ManyToManyField(related_name="read_articles", to="smoke_relations.person"),
        ),
    ]
