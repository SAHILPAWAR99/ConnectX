
import uuid

from django.db import migrations


def populate_client_ids(apps, schema_editor):
    Message = apps.get_model("chat", "Message")

    for message in Message.objects.filter(
        client_id__isnull=True
    ).iterator():

        message.client_id = uuid.uuid4()

        message.save(update_fields=["client_id"])


class Migration(migrations.Migration):

    dependencies = [
        ("chat", "0004_message_client_id"),
    ]

    operations = [
        migrations.RunPython(
            populate_client_ids,
            migrations.RunPython.noop
        ),
    ]
