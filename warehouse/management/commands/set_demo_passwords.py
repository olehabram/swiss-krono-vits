"""Set teaching account passwords with hidden local input, never command-line secrets."""

from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from .seed_demo import DEMO_USERS


class Command(BaseCommand):
    help = "Задати паролі навчальних облікових записів через приховане локальне введення."

    def add_arguments(self, parser):
        parser.add_argument(
            "--username",
            choices=[item[0] for item in DEMO_USERS],
            help="Змінити пароль лише одного навчального облікового запису.",
        )

    def handle(self, *args, **options):
        updates = []
        for username, role, _, _ in DEMO_USERS:
            if options["username"] and options["username"] != username:
                continue
            try:
                user = get_user_model().objects.get(username=username)
            except get_user_model().DoesNotExist as exc:
                raise CommandError("Спочатку виконайте seed_demo.") from exc
            if not user.groups.filter(name=role).exists():
                raise CommandError(f"Користувач {username} має іншу роль; пароль не змінено.")
            self.stdout.write(f"{username} – {role}")
            if user.has_usable_password():
                answer = input("Пароль уже задано. Змінити його? [так/ні]: ").strip().casefold()
                if answer != "так":
                    continue
            password = getpass("Новий пароль (введення приховане): ")
            repeated = getpass("Повторіть пароль: ")
            if password != repeated:
                raise CommandError("Паролі не збігаються. Жоден пароль не змінено.")
            try:
                validate_password(password, user=user)
            except ValidationError as exc:
                raise CommandError(" ".join(exc.messages) + " Жоден пароль не змінено.") from exc
            updates.append((user, password))
        with transaction.atomic():
            for user, password in updates:
                user.set_password(password)
                user.save(update_fields=["password"])
        self.stdout.write(self.style.SUCCESS(f"Локально змінено паролів: {len(updates)}."))
