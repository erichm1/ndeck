from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('deck', '0041_prompts_lock'),
    ]

    operations = [
        migrations.CreateModel(
            name='GeoLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('lat', models.FloatField()),
                ('lon', models.FloatField()),
                ('acc', models.IntegerField(blank=True, null=True)),
                ('street', models.CharField(blank=True, max_length=200)),
                ('source', models.CharField(default='windows', max_length=12)),
            ],
            options={'ordering': ['-at']},
        ),
    ]
