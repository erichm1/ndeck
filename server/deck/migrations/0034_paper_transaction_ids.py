"""A UUID for every transaction of the paper account: each trade's opening and closing, each deposit.
Existing rows get theirs here (a default on a new column would give them all the same one)."""
import uuid

from django.db import migrations, models


def fill(apps, schema_editor):
    Trade, Deposit = apps.get_model("deck", "PaperTrade"), apps.get_model("deck", "PaperDeposit")
    for t in Trade.objects.all():
        t.uid = uuid.uuid4()
        t.close_uid = uuid.uuid4() if t.closed else None
        t.save(update_fields=["uid", "close_uid"])
    for d in Deposit.objects.all():
        d.uid = uuid.uuid4()
        d.save(update_fields=["uid"])


class Migration(migrations.Migration):

    dependencies = [
        ('deck', '0033_markets_key'),
    ]

    operations = [
        migrations.AddField(model_name='papertrade', name='uid', field=models.UUIDField(null=True, editable=False)),
        migrations.AddField(model_name='papertrade', name='close_uid',
                            field=models.UUIDField(null=True, blank=True, editable=False)),
        migrations.AddField(model_name='paperdeposit', name='uid', field=models.UUIDField(null=True, editable=False)),
        migrations.RunPython(fill, migrations.RunPython.noop),
        migrations.AlterField(model_name='papertrade', name='uid',
                              field=models.UUIDField(default=uuid.uuid4, unique=True, editable=False)),
        migrations.AlterField(model_name='papertrade', name='close_uid',
                              field=models.UUIDField(null=True, blank=True, unique=True, editable=False)),
        migrations.AlterField(model_name='paperdeposit', name='uid',
                              field=models.UUIDField(default=uuid.uuid4, unique=True, editable=False)),
    ]
