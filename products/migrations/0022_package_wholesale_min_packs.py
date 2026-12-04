from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('products', '0021_packaging_write_compatibility')]

    operations = [
        migrations.AddField(
            model_name='productpackaging',
            name='wholesale_min_packs',
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='productpackaging',
            constraint=models.CheckConstraint(
                condition=models.Q(wholesale_min_packs__isnull=True) | models.Q(
                    wholesale_min_packs__gt=0, wholesale_min_packs__lt=10000000000,
                ),
                name='pack_wholesale_min_packs_range',
            ),
        ),
    ]
