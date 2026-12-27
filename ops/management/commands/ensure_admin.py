"""Make the first main admin from FIRST_ADMIN_EMAIL if the portal has none yet.

Runs at every start (bin/start-web.sh), so a new server needs nobody to type anything. Does nothing once there is one.
"""

import os

from django.core.management.base import BaseCommand

from people.accounts import Level, give_level
from people.models import Person


class Command(BaseCommand):
    help = "Make the person with FIRST_ADMIN_EMAIL a main admin when there is none."

    def handle(self, *args, **options):
        email = os.environ.get("FIRST_ADMIN_EMAIL", "").strip().lower()
        if not email or Person.objects.filter(is_superuser=True).exists():
            return
        person = Person.objects.filter(email__iexact=email).first() or Person.objects.create_superuser(email)
        give_level(person, Level.MAIN)
        self.stdout.write(f"First admin is {email}. Sign in at /signin/ with that email.")
