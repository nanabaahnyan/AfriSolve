from django.db import migrations


def remap_status(apps, schema_editor):
    Team = apps.get_model("teams", "Team")
    Team.objects.filter(status__in=["draft", "pending_admin"]).update(status="forming")
    Team.objects.filter(status="rejected").update(status="failed")


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("teams", "0003_teaminvitation_expires_at_teaminvitation_invited_by_and_more"),
    ]

    operations = [
        migrations.RunPython(remap_status, noop_reverse),
    ]
