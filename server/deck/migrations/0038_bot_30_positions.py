from django.db import migrations, models


def to_30(apps, schema_editor):
    """Bots on the old default (5 positions) use all 30 now."""
    apps.get_model("deck", "TradingBot").objects.filter(max_positions=5).update(max_positions=30)


class Migration(migrations.Migration):

    dependencies = [
        ("deck", "0037_bot_pace"),
    ]

    operations = [
        migrations.AlterField(
            model_name="tradingbot",
            name="max_positions",
            field=models.SmallIntegerField(default=30),
        ),
        migrations.RunPython(to_30, migrations.RunPython.noop),
    ]
