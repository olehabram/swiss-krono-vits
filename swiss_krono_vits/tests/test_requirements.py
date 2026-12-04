from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils.formats import localize

from swiss_krono_vits import services
from swiss_krono_vits.models import IssueRequest, Operation, Pallet
from swiss_krono_vits.tests.test_services import ServiceFixtures


class RequirementCoverageTests(ServiceFixtures, TestCase):
    def test_missing_each_analysis_prevents_confirmation(self):
        for field, name in (
            ("saturation", "насичення"),
            ("moisture", "вологість"),
            ("resin", "вміст смол"),
            ("bstage", "бістейдж"),
        ):
            with self.subTest(missing=field):
                pallet = self.draft(f"missing-{field}", **{field: None})
                with self.assertRaisesMessage(ValidationError, name):
                    services.confirm_lab(self.lab, pallet.pk, pallet.revision)
                pallet.refresh_from_db()
                self.assertEqual(pallet.state, Pallet.State.DRAFT)
                self.assertIsNone(pallet.lab_confirmed_at)
                self.assertIsNone(pallet.label_confirmed_at)

    def test_confirmed_label_matches_card_and_keeps_physical_confirmation_separate(self):
        pallet = self.draft(saturation_unit="%", moisture_unit="%", resin_unit="%", bstage_unit="с")
        services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        self.client.force_login(self.lab)
        response = self.client.get(reverse("swiss_krono_vits:pallet_label", args=[pallet.pk]))
        self.assertNotContains(response, "Чернетка – не для видачі")
        self.assertContains(response, "<h2>№4420</h2>", html=True)
        self.assertContains(response, "<strong>НИЗ</strong>", html=True)
        self.assertContains(response, "<strong>100</strong>", html=True)
        for name, value, unit in (
            ("Насичення", "10.0000", "%"),
            ("Вологість", "20.0000", "%"),
            ("Вміст смол", "30.0000", "%"),
            ("Бістейдж", "40.0000", "с"),
        ):
            with self.subTest(analysis=name):
                value_text = localize(Decimal(value))
                row = f"<tr><td>{name}</td><td>{value_text}</td><td>{unit}</td></tr>"
                self.assertContains(response, row, html=True)
        pallet.refresh_from_db()
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertIsNone(pallet.label_confirmed_by_id)
        self.assertIsNone(pallet.label_confirmed_at)

    def test_search_filters_and_stock_totals_for_all_states(self):
        on_rack = self.stock("4420")
        services.move_pallet(self.driver, on_rack.pk, self.slot.pk)
        in_temp = self.draft("4421", decor="Мармур", position=Pallet.Position.TOP, sheet_count=75)
        services.confirm_lab(self.lab, in_temp.pk, in_temp.revision)
        services.confirm_label(self.lab, in_temp.pk, in_temp.revision)
        services.receive_pallet(self.driver, in_temp.pk)
        draft = self.draft("5501")
        ready = self.ready("5502")
        issued = self.stock("5503")
        services.issue_pallet(self.driver, issued.pk, self.line.pk, "Навчальне замовлення")

        self.client.force_login(self.operator)
        register_url = reverse("swiss_krono_vits:pallet_list")
        for query, expected in (
            ({"q": "4420"}, [on_rack]),
            ({"q": "442"}, [on_rack, in_temp]),
            ({"decor": "Мармур"}, [in_temp]),
            ({"position": "bottom"}, [on_rack, draft, ready, issued]),
            ({"state": "ready"}, [ready]),
            ({"location": self.slot.pk}, [on_rack]),
        ):
            with self.subTest(query=query):
                response = self.client.get(register_url, query)
                self.assertEqual(response.status_code, 200)
                self.assertCountEqual(response.context["page_obj"], expected)
        empty = self.client.get(register_url, {"q": "4420", "decor": "Мармур"})
        self.assertContains(empty, "Палет не знайдено")
        self.assertEqual(empty.context["totals"]["pallet_count"], 0)

        stock_url = reverse("swiss_krono_vits:stock_list")
        for query, expected, sheets in (
            ({}, [on_rack, in_temp], 175),
            ({"location": self.slot.pk}, [on_rack], 100),
            ({"position": "top", "decor": "Мармур"}, [in_temp], 75),
        ):
            with self.subTest(stock_filters=query):
                stock = self.client.get(stock_url, query)
                self.assertEqual(stock.status_code, 200)
                self.assertCountEqual(stock.context["page_obj"], expected)
                totals = {"pallet_count": len(expected), "sheet_total": sheets}
                self.assertEqual(stock.context["totals"], totals)
                self.assertEqual(stock.context["stock_totals"], totals)

    def test_request_actions_require_driver_or_author_at_http_boundary(self):
        pallet = self.stock()
        request = services.create_request(self.operator, pallet.pk, self.line.pk)
        other_operator = get_user_model().objects.create_user("second-operator")
        other_operator.groups.add(self.operator.groups.get())
        for user, action in (
            (self.lab, "fulfill"),
            (self.operator, "fulfill"),
            (self.lab, "cancel"),
            (self.driver, "cancel"),
            (other_operator, "cancel"),
        ):
            with self.subTest(user=user.username, action=action):
                self.client.force_login(user)
                url = reverse("swiss_krono_vits:request_action", args=[request.pk, action])
                self.assertEqual(self.client.post(url).status_code, 403)
        request.refresh_from_db()
        pallet.refresh_from_db()
        self.assertEqual(request.status, IssueRequest.Status.NEW)
        self.assertIsNone(request.closed_at)
        self.assertEqual(pallet.state, Pallet.State.STOCK)
        self.assertEqual(pallet.location_id, self.temporary.pk)
        self.assertEqual(pallet.operations.get().kind, Operation.Kind.RECEIVE)

        self.client.force_login(self.operator)
        cancel = reverse("swiss_krono_vits:request_action", args=[request.pk, "cancel"])
        self.assertRedirects(self.client.post(cancel), reverse("swiss_krono_vits:request_list"))
        request.refresh_from_db()
        self.assertEqual(request.status, IssueRequest.Status.CANCELLED)
        self.assertEqual(request.closed_by_id, self.operator.pk)
        self.assertIsNotNone(request.closed_at)
        self.assertEqual(pallet.operations.count(), 1)
