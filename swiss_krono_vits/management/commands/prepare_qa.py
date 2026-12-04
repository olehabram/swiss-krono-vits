"""Build an isolated load fixture and local, short-lived browser credentials."""

import io
import json
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.test import Client

from scripts.bootstrap_db import protect_file
from swiss_krono_vits.models import Pallet
from swiss_krono_vits.roles import DRIVER, LAB, OPERATOR


class Command(BaseCommand):
    help = "Підготувати 10 000 навчальних палет лише в load_swiss_krono_vits."

    @transaction.atomic
    def handle(self, *args, **options):
        if connection.settings_dict["NAME"] != "load_swiss_krono_vits":
            raise CommandError("Команда дозволена лише в окремій load_swiss_krono_vits.")
        call_command("seed_demo", stdout=io.StringIO())
        roles = {}
        credentials = {}
        users = []
        specs = [("qa_lab", LAB), ("qa_driver", DRIVER), ("qa_operator", OPERATOR)]
        specs += [(f"qa_load_{index}", OPERATOR) for index in range(10)]
        for username, role in specs:
            user, _ = get_user_model().objects.get_or_create(username=username)
            if user.is_superuser or user.is_staff:
                raise CommandError("Наявний QA-користувач має підвищені права; зупинено.")
            password = secrets.token_urlsafe(24)
            user.set_password(password)
            user.save(update_fields=["password"])
            user.groups.set([Group.objects.get(name=role)])
            client = Client()
            client.force_login(user)
            session = client.session
            session.set_expiry(3600)
            session.save()
            if username.startswith("qa_load_"):
                users.append({"username": username, "session_key": session.session_key})
            else:
                key = username.removeprefix("qa_")
                roles[key] = session.session_key
                credentials[key] = {"username": username, "password": password}
        owner = get_user_model().objects.get(username="qa_lab")
        # Repeated browser scenarios may add records. Preserve them and report the actual count.
        remaining = max(0, 10000 - Pallet.objects.count())
        existing = set(
            Pallet.objects.filter(number__startswith="QA-").values_list("number", flat=True)
        )
        records = []
        index = 1
        while len(records) < remaining:
            number = f"QA-{index:05}"
            if number not in existing:
                records.append(
                    Pallet(
                        number=number,
                        decor=f"Навчальний декор {index % 12:02}",
                        position="top" if index % 2 else "bottom",
                        sheet_count=100 + index % 900,
                        created_by=owner,
                        is_demo=True,
                    )
                )
            index += 1
        Pallet.objects.bulk_create(records, batch_size=500)
        samples = list(
            Pallet.objects.filter(number__startswith="QA-")
            .order_by("number")
            .values("id", "number")[:100]
        )
        report = {
            "base_url": "http://127.0.0.1:8001",
            "database": "load_swiss_krono_vits",
            "pallet_count": Pallet.objects.count(),
            "roles": roles,
            "credentials": credentials,
            "users": users,
            "pallets": samples,
        }
        target = settings.BASE_DIR / "local" / "qa-sessions.json"
        target.parent.mkdir(exist_ok=True)
        target.touch(exist_ok=True)
        protect_file(target)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.stdout.write(
            f"QA fixture: {report['pallet_count']} pallets, 10 load users, 3 roles; "
            "local sessions protected."
        )
