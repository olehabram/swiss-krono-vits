"""Idempotent, non-destructive teaching data created through the business services."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from swiss_krono_vits import services
from swiss_krono_vits.models import Location, Pallet
from swiss_krono_vits.roles import DRIVER, LAB, OPERATOR

DEMO_USERS = (
    ("lab", LAB, "Навчальний", "лаборант"),
    ("driver", DRIVER, "Навчальний", "водій"),
    ("operator", OPERATOR, "Навчальний", "оператор"),
)


def ensure_users():
    users = {}
    for username, role, first_name, last_name in DEMO_USERS:
        group, _ = Group.objects.get_or_create(name=role)
        user, created = get_user_model().objects.get_or_create(
            username=username,
            defaults={"first_name": first_name, "last_name": last_name},
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=["password"])
            user.groups.add(group)
        elif not user.groups.filter(pk=group.pk).exists():
            raise CommandError(
                f"Обліковий запис {username} уже існує з іншими правами. "
                "Його дані не змінено; узгодьте навчальні облікові записи вручну."
            )
        if not user.is_active:
            raise CommandError(
                f"Обліковий запис {username} вимкнений. Його не активовано автоматично."
            )
        users[username] = user
    return users


def ensure_location(code, name, kind):
    location, created = Location.objects.get_or_create(
        code=code, defaults={"name": name, "kind": kind}
    )
    if not created and location.kind != kind:
        raise CommandError(f"Місце {code} вже існує з іншим типом. Його не змінено.")
    return location


class Command(BaseCommand):
    help = "Додати навчальні ролі, місця й палети без зміни наявних даних або паролів."

    def add_arguments(self, parser):
        parser.add_argument(
            "--defense",
            action="store_true",
            help="Підготувати показ D1, D3, D2 у порожній демонстраційній базі.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["defense"]:
            database = connection.settings_dict["NAME"]
            if not (
                database == "demo_swiss_krono_vits"
                or database.startswith("demo_swiss_krono_vits_")
                or database == connection.settings_dict["TEST"]["NAME"]
            ):
                raise CommandError("Для показу оберіть окрему базу demo_swiss_krono_vits.")
            if Pallet.objects.exists() or Location.objects.exists():
                raise CommandError("Для нового показу потрібна база без наявних палет і місць.")
        users = ensure_users()
        temporary = Location.objects.filter(kind=Location.Kind.TEMP).first()
        if temporary is None:
            ensure_location("TEMP", "Тимчасова зона", Location.Kind.TEMP)
        slots = {
            code: ensure_location(code, f"Палетомісце {code}", Location.Kind.SLOT)
            for code in ("10B", "10C", "11A", "11B")
        }
        lines = {
            code: ensure_location(code, f"Ламінат №{code}", Location.Kind.LINE)
            for code in ("3", "4", "8")
        }
        lab, driver, operator = users["lab"], users["driver"], users["operator"]
        samples = (
            ("4420", Pallet.Position.BOTTOM, 1000, "ready"),
            ("DEMO-4401", Pallet.Position.TOP, 500, "draft"),
            ("DEMO-4403", Pallet.Position.TOP, 1200, "stock"),
            ("DEMO-4404", Pallet.Position.BOTTOM, 900, "issued"),
            ("DEMO-4405", Pallet.Position.TOP, 800, "requested"),
            ("DEMO-4406", Pallet.Position.BOTTOM, 600, "cancelled"),
        )
        if options["defense"]:
            # D1 creates 4420 in the UI. D3 starts with 4421 already received in TEMP.
            samples = (("4421", Pallet.Position.TOP, 400, "temporary"),)
        created_count = 0
        for number, position, sheet_count, target in samples:
            if Pallet.objects.filter(number=number).exists():
                continue
            values = {
                "number": number,
                "decor": "Навчальні дані – декор DEMO",
                "position": position,
                "sheet_count": sheet_count,
            }
            if target != "draft":
                values.update(
                    grammage=Decimal("1.0000"),
                    line_speed=Decimal("1.0000"),
                    production_operator="Навчальний оператор виробничої лінії",
                    saturation=Decimal("1.0000"),
                    moisture=Decimal("1.0000"),
                    resin=Decimal("1.0000"),
                    bstage=Decimal("1.0000"),
                )
            pallet = services.create_pallet(lab, values)
            pallet.is_demo = True
            pallet.save(update_fields=["is_demo"])
            created_count += 1
            if target == "draft":
                continue
            services.confirm_lab(lab, pallet.pk, pallet.revision)
            services.confirm_label(lab, pallet.pk, pallet.revision)
            if target == "ready":
                continue
            services.receive_pallet(driver, pallet.pk)
            if target == "stock":
                # Do not displace a real occupant when adding teaching data to an existing DB.
                if not Pallet.objects.filter(slot=slots["11A"]).exists():
                    services.move_pallet(driver, pallet.pk, slots["11A"].pk, "Навчальне розміщення")
            elif target == "issued":
                request = services.create_request(operator, pallet.pk, lines["3"].pk)
                services.fulfill_request(driver, request.pk)
            elif target == "requested":
                services.create_request(operator, pallet.pk, lines["4"].pk)
            elif target == "cancelled":
                request = services.create_request(operator, pallet.pk, lines["8"].pk)
                services.cancel_request(operator, request.pk)
        self.stdout.write(self.style.SUCCESS(f"Створено навчальних палет: {created_count}."))
        self.stdout.write("Наявні картки, операції, заявки та паролі збережено.")
        self.stdout.write("Локальні паролі: python manage.py set_demo_passwords")
        self.stdout.write(
            "Значення аналізів умовні; одиниці не уточнені. Це не виробничі нормативи."
        )
