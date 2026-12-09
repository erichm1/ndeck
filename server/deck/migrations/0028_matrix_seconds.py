"""The Matrix screen saver: on / off becomes how long it runs (0 off, 30 s, 1 min, 3 min).
A deck or profile that had it on keeps it on, for 30 s."""
from django.db import migrations, models

TIMES = [(0, "Disabled"), (30, "30 s"), (60, "1 min"), (180, "3 min")]


def copy_switch(apps, schema_editor):
    for model in ("Device", "Profile"):
        apps.get_model("deck", model).objects.filter(matrix_on_idle=True).update(matrix_seconds=30)


def copy_back(apps, schema_editor):
    for model in ("Device", "Profile"):
        apps.get_model("deck", model).objects.filter(matrix_seconds__gt=0).update(matrix_on_idle=True)


class Migration(migrations.Migration):

    dependencies = [
        ("deck", "0027_vault_code_via"),
    ]

    operations = [
        migrations.AddField(
            model_name="device",
            name="matrix_seconds",
            field=models.PositiveSmallIntegerField(
                choices=TIMES, default=0, verbose_name="Matrix screen saver on the clock screen",
                help_text="Green falling characters take the whole screen for this long after the last card "
                          "(after Claude Code), then the clock comes back. 0 = off"),
        ),
        migrations.AddField(
            model_name="profile",
            name="matrix_seconds",
            field=models.PositiveSmallIntegerField(choices=TIMES, default=0,
                                                   verbose_name="Matrix screen saver on the clock screen"),
        ),
        migrations.RunPython(copy_switch, copy_back),
        migrations.RemoveField(model_name="device", name="matrix_on_idle"),
        migrations.RemoveField(model_name="profile", name="matrix_on_idle"),
    ]
