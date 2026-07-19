from django.db import migrations


def backfill_ghana_card_hash(apps, schema_editor):
    """Encrypts any pre-existing plaintext Ghana Card numbers and computes
    their lookup hash (FR-03/FR-08), since EncryptedCharField/hash only take
    effect on save() and existing rows predate this feature."""
    CustomUser = apps.get_model('users', 'CustomUser')
    # Use the real model (not the historical one) so EncryptedCharField's
    # encryption and CustomUser.save()'s hash computation both run.
    from users.models import CustomUser as RealCustomUser

    for user in CustomUser.objects.exclude(ghana_card_number__isnull=True).exclude(ghana_card_number__exact=''):
        real_user = RealCustomUser.objects.get(pk=user.pk)
        real_user.save()


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0007_customuser_ghana_card_number_hash_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill_ghana_card_hash, migrations.RunPython.noop),
    ]
