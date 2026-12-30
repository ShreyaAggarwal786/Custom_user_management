from django.db.models.signals import post_save
from django.dispatch import receiver
from django.db import transaction

from .models import Issues
from .utils import send_issue_email


@receiver(post_save, sender= Issues)
def issues_created_signal(sender, instance,created, **kwargs):
    if created:
        transaction.on_commit( lambda: send_issue_email(instance))
