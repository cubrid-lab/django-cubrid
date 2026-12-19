from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_case", "0001_initial")]

    operations = [
        migrations.AlterField(
            model_name="item",
            name="label",
            field=models.CharField(max_length=60, db_column="ItemLabel", db_index=True),
        ),
        migrations.AddField(
            model_name="item",
            name="owner",
            field=models.ForeignKey(
                db_column="OwnerRef",
                null=True,
                on_delete=models.CASCADE,
                to="smoke_case.owner",
            ),
        ),
        migrations.AddField(
            model_name="item",
            name="amount",
            field=models.IntegerField(db_column="SizeValue", default=0),
        ),
        migrations.RenameField(model_name="item", old_name="amount", new_name="size"),
        migrations.AlterField(
            model_name="item",
            name="size",
            field=models.IntegerField(db_column="Size_Value", default=0),
        ),
        migrations.AddIndex(
            model_name="item",
            index=models.Index(fields=["size", "-label"], name="Smoke_Case_Size_Idx"),
        ),
        migrations.AddConstraint(
            model_name="item",
            constraint=models.UniqueConstraint(
                fields=["owner", "label"], name="Smoke_Case_Owner_Label"
            ),
        ),
    ]
