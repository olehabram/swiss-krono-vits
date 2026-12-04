"""Rehearse the defense on the teaching fixture through the three roles' HTTP screens."""

import io

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from swiss_krono_vits.models import IssueRequest, Location, Operation, Pallet


class DefenseDemoTests(TestCase):
    def assert_stock(self, client, numbers, sheets):
        response = client.get(reverse("swiss_krono_vits:stock_list"))
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual([p.number for p in response.context["page_obj"]], numbers)
        self.assertEqual(
            response.context["totals"], {"pallet_count": len(numbers), "sheet_total": sheets}
        )

    def test_d1_d3_d2(self):
        call_command("seed_demo", defense=True, stdout=io.StringIO())
        lab, driver, operator = Client(), Client(), Client()
        for client, username in ((lab, "lab"), (driver, "driver"), (operator, "operator")):
            client.force_login(get_user_model().objects.get(username=username))

        temp = Location.objects.get(code="TEMP")
        slot = Location.objects.get(code="10B")
        line = Location.objects.get(code="3")
        second = Pallet.objects.get(number="4421")
        self.assertEqual((second.state, second.location_id), (Pallet.State.STOCK, temp.pk))
        self.assert_stock(operator, ["4421"], 400)
        self.assertFalse(Pallet.objects.filter(slot=slot).exists())

        # D1. Create a new card, confirm the analyses and label, receive, then place it.
        data = {
            "number": "4420",
            "decor": "Навчальний декор D1",
            "position": "bottom",
            "sheet_count": 1000,
            "saturation": 1,
            "moisture": 2,
            "resin": 3,
            "bstage": 4,
        }
        self.assertEqual(lab.post(reverse("swiss_krono_vits:pallet_create"), data).status_code, 302)
        pallet = Pallet.objects.get(number="4420")
        self.assertEqual(pallet.state, Pallet.State.DRAFT)

        def action(client, card, name, **fields):
            return client.post(
                reverse("swiss_krono_vits:pallet_action", args=[card.pk, name]), fields
            )

        revision = pallet.revision
        self.assertEqual(
            action(lab, pallet, "confirm-lab", expected_revision=revision).status_code, 302
        )
        label = lab.get(reverse("swiss_krono_vits:pallet_label", args=[pallet.pk]))
        self.assertContains(label, "№4420")
        self.assertNotContains(label, "Чернетка – не для видачі")
        pallet.refresh_from_db()
        self.assertEqual(pallet.lab_revision, revision)
        self.assertIsNone(pallet.label_confirmed_at)
        self.assertEqual(
            action(lab, pallet, "confirm-label", expected_revision=revision).status_code, 302
        )
        pallet.refresh_from_db()
        self.assertEqual((pallet.state, pallet.label_revision), (Pallet.State.READY, revision))
        self.assertEqual(action(driver, pallet, "receive").status_code, 302)
        pallet.refresh_from_db()
        self.assertEqual((pallet.state, pallet.location_id), (Pallet.State.STOCK, temp.pk))
        self.assertEqual(action(driver, pallet, "move", location=slot.pk).status_code, 302)
        pallet.refresh_from_db()
        self.assertEqual((pallet.location_id, pallet.slot_id), (slot.pk, slot.pk))
        self.assert_stock(operator, ["4420", "4421"], 1400)

        # D3. A refusal must preserve both complete cards, history, requests and stock.
        cards_before = list(Pallet.objects.order_by("pk").values())
        history_before = list(Operation.objects.order_by("pk").values())
        self.assertFalse(IssueRequest.objects.exists())
        denied = action(driver, second, "move", location=slot.pk)
        self.assertContains(denied, "Адресне палетомісце вже зайняте іншою палетою.")
        self.assertEqual(list(Pallet.objects.order_by("pk").values()), cards_before)
        self.assertEqual(list(Operation.objects.order_by("pk").values()), history_before)
        self.assertFalse(IssueRequest.objects.exists())
        self.assert_stock(operator, ["4420", "4421"], 1400)

        # D2. Fulfillment closes the request and records a whole-pallet issue from the slot.
        self.assertEqual(action(operator, pallet, "request", line=line.pk).status_code, 302)
        request = IssueRequest.objects.get(pallet=pallet, target_line=line)
        self.assertEqual(request.status, IssueRequest.Status.NEW)
        fulfill_url = reverse("swiss_krono_vits:request_action", args=[request.pk, "fulfill"])
        self.assertEqual(driver.post(fulfill_url).status_code, 302)
        pallet.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(
            (pallet.state, pallet.location_id, pallet.sheet_count),
            (Pallet.State.ISSUED, line.pk, 1000),
        )
        self.assertFalse(Pallet.objects.filter(slot=slot).exists())
        self.assert_stock(operator, ["4421"], 400)
        self.assertEqual(
            (request.status, request.closed_by.username), (IssueRequest.Status.FULFILLED, "driver")
        )
        self.assertIsNotNone(request.closed_at)

        history = operator.get(reverse("swiss_krono_vits:history"))
        self.assertEqual(history.status_code, 200)
        self.assertEqual(
            [
                (op.kind, op.from_location_id, op.to_location_id, op.request_id, op.actor.username)
                for op in history.context["page_obj"]
                if op.pallet_id == pallet.pk
            ],
            [
                (Operation.Kind.ISSUE, slot.pk, line.pk, request.pk, "driver"),
                (Operation.Kind.PLACE, temp.pk, slot.pk, None, "driver"),
                (Operation.Kind.RECEIVE, None, temp.pk, None, "driver"),
            ],
        )
