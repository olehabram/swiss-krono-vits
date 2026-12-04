import io
import secrets

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from swiss_krono_vits import services
from swiss_krono_vits.models import IssueRequest, Location, Operation, Pallet


class DemoDataTests(TestCase):
    def seed(self):
        call_command("seed_demo", stdout=io.StringIO())

    def test_seed_is_idempotent_and_preserves_passwords_and_completed_movement(self):
        self.seed()
        lab = get_user_model().objects.get(username="lab")
        driver = get_user_model().objects.get(username="driver")
        self.assertFalse(lab.has_usable_password())
        lab.set_password(secrets.token_urlsafe(24))
        lab.save(update_fields=["password"])
        original_hash = lab.password
        pallet = Pallet.objects.get(number="4420")
        self.assertEqual(pallet.state, Pallet.State.READY)
        services.receive_pallet(driver, pallet.pk)
        services.move_pallet(driver, pallet.pk, Location.objects.get(code="10B").pk)
        counts = (Pallet.objects.count(), Operation.objects.count(), IssueRequest.objects.count())

        self.seed()

        self.assertEqual(
            counts,
            (Pallet.objects.count(), Operation.objects.count(), IssueRequest.objects.count()),
        )
        pallet.refresh_from_db()
        lab.refresh_from_db()
        self.assertEqual(pallet.state, Pallet.State.STOCK)
        self.assertEqual(pallet.location.code, "10B")
        self.assertEqual(lab.password, original_hash)
        self.assertTrue(Pallet.objects.filter(is_demo=True).count() == 6)

    def test_seed_does_not_take_over_existing_unrelated_account(self):
        existing = get_user_model().objects.create_user(username="lab")
        with self.assertRaises(CommandError):
            self.seed()
        existing.refresh_from_db()
        self.assertEqual(existing.groups.count(), 0)
        self.assertEqual(Pallet.objects.count(), 0)
        self.assertEqual(Location.objects.count(), 0)

    def test_seed_preserves_existing_user_pallet_number(self):
        self.seed()
        draft = Pallet.objects.get(number="DEMO-4401")
        lab = get_user_model().objects.get(username="lab")
        services.update_pallet(lab, draft.pk, {"decor": "Власний запис"}, draft.revision)
        self.seed()
        draft.refresh_from_db()
        self.assertEqual(draft.decor, "Власний запис")
        self.assertEqual(draft.state, Pallet.State.DRAFT)
