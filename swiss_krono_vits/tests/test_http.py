"""HTTP acceptance checks: role boundaries, CSRF, forms and complete user journeys."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse

from swiss_krono_vits import services
from swiss_krono_vits.models import Location, Pallet
from swiss_krono_vits.roles import DRIVER, LAB, OPERATOR


class HttpAcceptanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {}
        for name, role in (("lab", LAB), ("driver", DRIVER), ("operator", OPERATOR)):
            user = get_user_model().objects.create_user(name)
            user.groups.add(Group.objects.create(name=role))
            cls.users[name] = user
        cls.temp = Location.objects.create(code="TEMP", name="Тимчасова зона", kind="temp")
        cls.slot = Location.objects.create(code="10B", name="10B", kind="slot")
        cls.line = Location.objects.create(code="3", name="Ламінат №3", kind="line")

    def draft(self, number="4420"):
        return services.create_pallet(
            self.users["lab"],
            {
                "number": number,
                "decor": "Навчальний папір",
                "position": "bottom",
                "sheet_count": 400,
                "saturation": 1,
                "moisture": 2,
                "resin": 3,
                "bstage": 4,
            },
        )

    def action_url(self, pallet, action):
        return reverse("swiss_krono_vits:pallet_action", args=[pallet.pk, action])

    def test_minimum_draft_fields_and_inline_validation(self):
        self.client.force_login(self.users["lab"])
        url = reverse("swiss_krono_vits:pallet_create")
        data = {"number": "4420", "decor": "Демо", "position": "top", "sheet_count": "100"}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Pallet.objects.get(number="4420").state, "draft")
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors.get("number"))
        data.update(number="4421", sheet_count="2.5")
        response = self.client.post(url, data)
        self.assertTrue(response.context["form"].errors.get("sheet_count"))
        self.assertFalse(Pallet.objects.filter(number="4421").exists())

    def test_three_role_full_journey_and_print_does_not_confirm(self):
        pallet = self.draft()
        self.client.force_login(self.users["lab"])
        label_url = reverse("swiss_krono_vits:pallet_label", args=[pallet.pk])
        self.assertContains(self.client.get(label_url), "Чернетка")
        for action in ("confirm-lab", "confirm-label"):
            response = self.client.post(self.action_url(pallet, action), {"expected_revision": 1})
            self.assertEqual(response.status_code, 302)
            if action == "confirm-lab":
                self.assertEqual(self.client.get(label_url).status_code, 200)
                pallet.refresh_from_db()
                self.assertIsNone(pallet.label_confirmed_at)
        self.client.force_login(self.users["driver"])
        self.assertEqual(self.client.post(self.action_url(pallet, "receive")).status_code, 302)
        self.assertEqual(
            self.client.post(
                self.action_url(pallet, "move"), {"location": self.slot.pk}
            ).status_code,
            302,
        )
        self.client.force_login(self.users["operator"])
        self.assertEqual(
            self.client.post(
                self.action_url(pallet, "request"), {"line": self.line.pk}
            ).status_code,
            302,
        )
        request = pallet.requests.get()
        self.client.force_login(self.users["driver"])
        response = self.client.post(
            reverse("swiss_krono_vits:request_action", args=[request.pk, "fulfill"])
        )
        self.assertEqual(response.status_code, 302)
        pallet.refresh_from_db()
        self.assertEqual(pallet.state, "issued")
        self.assertEqual(pallet.location_id, self.line.pk)
        self.assertIsNone(pallet.slot_id)
        self.assertEqual(pallet.operations.count(), 3)

    def test_all_direct_actions_enforce_roles(self):
        pallet = self.draft()
        allowed = {
            "confirm-lab": "lab",
            "confirm-label": "lab",
            "delete": "lab",
            "receive": "driver",
            "move": "driver",
            "flip": "driver",
            "issue": "driver",
            "request": "operator",
        }
        for role, user in self.users.items():
            self.client.force_login(user)
            for action, expected in allowed.items():
                if role != expected:
                    with self.subTest(role=role, action=action):
                        self.assertEqual(
                            self.client.post(self.action_url(pallet, action)).status_code, 403
                        )
            for name in ("pallet_list", "stock_list", "request_list", "history"):
                self.assertEqual(
                    self.client.get(reverse(f"swiss_krono_vits:{name}")).status_code, 200
                )
        self.assertEqual(pallet.operations.count(), 0)

    def test_csrf_and_anonymous_and_no_role_access(self):
        pallet = self.draft()
        self.assertEqual(self.client.get(reverse("swiss_krono_vits:pallet_list")).status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.users["lab"])
        self.assertEqual(
            client.post(
                self.action_url(pallet, "confirm-lab"), {"expected_revision": 1}
            ).status_code,
            403,
        )
        outsider = get_user_model().objects.create_user("outsider")
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(reverse("swiss_krono_vits:pallet_list")).status_code, 403)

    def test_get_actions_do_not_mutate(self):
        pallet = self.draft()
        for role, actions in (
            ("lab", ("confirm-lab", "confirm-label", "delete")),
            ("driver", ("receive", "move", "flip", "issue")),
            ("operator", ("request",)),
        ):
            self.client.force_login(self.users[role])
            for action in actions:
                self.assertEqual(self.client.get(self.action_url(pallet, action)).status_code, 200)
        pallet.refresh_from_db()
        self.assertEqual(pallet.state, "draft")
        self.assertIsNone(pallet.lab_confirmed_at)
        self.assertEqual(pallet.operations.count(), 0)
        self.assertEqual(pallet.requests.count(), 0)

    def test_totals_cover_all_pages_and_stock_excludes_drafts(self):
        for number in range(30):
            self.draft(str(number))
        ready = Pallet.objects.first()
        services.confirm_lab(self.users["lab"], ready.pk, ready.revision)
        services.confirm_label(self.users["lab"], ready.pk, ready.revision)
        services.receive_pallet(self.users["driver"], ready.pk)
        self.client.force_login(self.users["operator"])
        response = self.client.get(reverse("swiss_krono_vits:pallet_list"), {"decor": "Навчальний"})
        self.assertEqual(len(response.context["page_obj"]), 25)
        self.assertEqual(response.context["totals"]["pallet_count"], 30)
        self.assertEqual(response.context["totals"]["sheet_total"], 12000)
        stock = self.client.get(reverse("swiss_krono_vits:stock_list"))
        self.assertEqual(stock.context["totals"]["pallet_count"], 1)
        self.assertEqual(stock.context["totals"]["sheet_total"], 400)

    def test_partial_issue_post_is_rejected(self):
        pallet = self.draft()
        services.confirm_lab(self.users["lab"], pallet.pk, 1)
        services.confirm_label(self.users["lab"], pallet.pk, 1)
        services.receive_pallet(self.users["driver"], pallet.pk)
        self.client.force_login(self.users["driver"])
        response = self.client.post(
            self.action_url(pallet, "issue"),
            {
                "line": self.line.pk,
                "note": "Паперове замовлення",
                "sheet_count": 1,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        pallet.refresh_from_db()
        self.assertEqual(pallet.state, "stock")

    def test_partial_request_fulfillment_post_leaves_request_and_pallet_unchanged(self):
        pallet = self.draft()
        services.confirm_lab(self.users["lab"], pallet.pk, pallet.revision)
        services.confirm_label(self.users["lab"], pallet.pk, pallet.revision)
        services.receive_pallet(self.users["driver"], pallet.pk)
        services.move_pallet(self.users["driver"], pallet.pk, self.slot.pk)
        issue_request = services.create_request(self.users["operator"], pallet.pk, self.line.pk)
        self.client.force_login(self.users["driver"])
        response = self.client.post(
            reverse("swiss_krono_vits:request_action", args=[issue_request.pk, "fulfill"]),
            {"sheet_count": 1},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        pallet.refresh_from_db()
        issue_request.refresh_from_db()
        self.assertEqual(pallet.state, "stock")
        self.assertEqual(pallet.location_id, self.slot.pk)
        self.assertEqual(pallet.slot_id, self.slot.pk)
        self.assertEqual(pallet.sheet_count, 400)
        self.assertEqual(issue_request.status, "new")
        self.assertIsNone(issue_request.closed_at)
        self.assertEqual(pallet.operations.count(), 2)
