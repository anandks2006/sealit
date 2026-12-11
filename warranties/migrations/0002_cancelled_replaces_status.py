from django.db import migrations, models


def status_to_cancelled(apps, schema_editor):
    Warranty = apps.get_model("warranties", "Warranty")
    Warranty.objects.filter(status="CANCELLED").update(cancelled=True)


def cancelled_to_status(apps, schema_editor):
    Warranty = apps.get_model("warranties", "Warranty")
    Warranty.objects.filter(cancelled=True).update(status="CANCELLED")


class Migration(migrations.Migration):
    dependencies = [("warranties", "0001_initial")]

    operations = [
        migrations.AddField("warranty", "cancelled", models.BooleanField(default=False)),
        migrations.RunPython(status_to_cancelled, cancelled_to_status),
        migrations.RemoveField("warranty", "status"),
    ]
