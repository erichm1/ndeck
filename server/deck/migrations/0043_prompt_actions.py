from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('deck', '0042_geolog'),
    ]

    operations = [
        migrations.AddField(
            model_name='promptsettings',
            name='actions',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='prompt',
            name='action',
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='prompt',
            name='state',
            field=models.CharField(choices=[('wait', 'Waiting'), ('run', 'Answering'), ('done', 'Done'), ('error', 'Failed'), ('stop', 'Stopped'), ('ask', 'Waiting for Confirm')], default='wait', max_length=5),
        ),
    ]
