from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier, Event
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase

from swiss_krono_vits import services
from swiss_krono_vits.models import IssueRequest, Location, Operation, Pallet
from swiss_krono_vits.roles import DRIVER, LAB, OPERATOR
from swiss_krono_vits.rules import lab_is_current, label_is_current


class ServiceFixtures:
    def setUp(self):
        super().setUp()
        users = []
        for username, role in (("lab", LAB), ("driver", DRIVER), ("operator", OPERATOR)):
            user = get_user_model().objects.create_user(username)
            user.groups.add(Group.objects.get_or_create(name=role)[0])
            users.append(user)
        self.lab, self.driver, self.operator = users
        self.temporary = Location.objects.create(code="TEMP", name="Тимчасова зона", kind="temp")
        self.slot = Location.objects.create(code="10B", name="10B", kind="slot")
        self.other_slot = Location.objects.create(code="11B", name="11B", kind="slot")
        self.line = Location.objects.create(code="3", name="Ламінат №3", kind="line")
        self.second_line = Location.objects.create(code="4", name="Ламінат №4", kind="line")

    def draft(self, number="4420", **overrides):
        data = {
            "number": number,
            "decor": "Навчальний дуб",
            "position": Pallet.Position.BOTTOM,
            "sheet_count": 100,
            "saturation": Decimal("10"),
            "moisture": Decimal("20"),
            "resin": Decimal("30"),
            "bstage": Decimal("40"),
        }
        return services.create_pallet(self.lab, data | overrides)

    def ready(self, number="4420"):
        pallet = self.draft(number)
        services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        return services.confirm_label(self.lab, pallet.pk, pallet.revision)

    def stock(self, number="4420"):
        return services.receive_pallet(self.driver, self.ready(number).pk)


class PreparationTests(ServiceFixtures, TestCase):
    def test_minimal_draft_unique_number_and_positive_integer_sheet_count(self):
        data = {"number": "A-1", "decor": "D", "position": "top", "sheet_count": 1}
        pallet = services.create_pallet(self.lab, data)
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertIsNone(pallet.saturation)
        with self.assertRaises(ValidationError):
            services.create_pallet(self.lab, data)
        for count in (0, -1, 1.5, "1.5", None, "", True):
            with self.subTest(count=count), self.assertRaises(ValidationError):
                services.create_pallet(self.lab, data | {"number": "invalid", "sheet_count": count})
        self.assertEqual(Pallet.objects.count(), 1)

    def test_confirmations_are_separate_and_capture_actor_and_time(self):
        pallet = self.draft()
        self.assertFalse(lab_is_current(pallet))
        with self.assertRaises(ValidationError):
            services.confirm_label(self.lab, pallet.pk, pallet.revision)
        pallet = services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertEqual(pallet.lab_confirmed_by_id, self.lab.pk)
        self.assertIsNotNone(pallet.lab_confirmed_at)
        pallet = services.confirm_label(self.lab, pallet.pk, pallet.revision)
        self.assertEqual(pallet.state, Pallet.State.READY)
        self.assertEqual(pallet.label_confirmed_by_id, self.lab.pk)
        self.assertIsNotNone(pallet.label_confirmed_at)

    def test_incomplete_and_nonfinite_analyses_cannot_be_confirmed(self):
        pallet = self.draft(saturation=None, moisture=None)
        with self.assertRaises(ValidationError) as error:
            services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        self.assertEqual(len(error.exception.messages), 2)
        with self.assertRaises(ValidationError):
            self.draft("invalid", saturation="NaN")

    def test_changed_analysis_or_unit_resets_both_confirmations(self):
        pallet = self.ready()
        pallet = services.update_pallet(self.lab, pallet.pk, {"saturation": 99}, pallet.revision)
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertIsNone(pallet.lab_confirmed_at)
        self.assertIsNone(pallet.label_confirmed_at)
        services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        pallet = services.confirm_label(self.lab, pallet.pk, pallet.revision)
        pallet = services.update_pallet(
            self.lab, pallet.pk, {"saturation_unit": "%"}, pallet.revision
        )
        self.assertFalse(lab_is_current(pallet))
        self.assertFalse(label_is_current(pallet))

    def test_other_printed_edit_resets_only_label_and_semantic_noop_preserves_confirmations(self):
        pallet = self.ready()
        old_time = pallet.lab_confirmed_at
        pallet = services.update_pallet(
            self.lab, pallet.pk, {"saturation": "10.0000"}, pallet.revision
        )
        self.assertTrue(label_is_current(pallet))
        pallet = services.update_pallet(self.lab, pallet.pk, {"sheet_count": 101}, pallet.revision)
        self.assertTrue(lab_is_current(pallet))
        self.assertEqual(pallet.lab_confirmed_at, old_time)
        self.assertFalse(label_is_current(pallet))
        self.assertEqual(pallet.state, Pallet.State.DRAFT)

    def test_stale_edit_and_confirmations_fail_without_overwriting_new_data(self):
        pallet = self.draft()
        old_revision = pallet.revision
        services.update_pallet(self.lab, pallet.pk, {"decor": "Новий декор"}, old_revision)
        actions = (
            lambda: services.update_pallet(
                self.lab, pallet.pk, {"decor": "Старий декор"}, old_revision
            ),
            lambda: services.confirm_lab(self.lab, pallet.pk, old_revision),
            lambda: services.confirm_label(self.lab, pallet.pk, old_revision),
            lambda: services.delete_pallet(self.lab, pallet.pk, old_revision),
        )
        for action in actions:
            with self.assertRaises(ValidationError):
                action()
        pallet.refresh_from_db()
        self.assertEqual(pallet.decor, "Новий декор")

    def test_service_roles_do_not_implicitly_allow_superuser(self):
        pallet = self.draft()
        self.operator.is_superuser = True
        self.operator.save()
        with self.assertRaises(PermissionDenied):
            services.confirm_lab(self.operator, pallet.pk, pallet.revision)
        with self.assertRaises(PermissionDenied):
            services.receive_pallet(self.lab, pallet.pk)
        with self.assertRaises(PermissionDenied):
            services.create_request(self.driver, pallet.pk, self.line.pk)
        self.lab.is_active = False
        self.lab.save()
        with self.assertRaises(PermissionDenied):
            services.confirm_lab(self.lab, pallet.pk, pallet.revision)

    def test_system_fields_are_not_editable(self):
        pallet = self.draft()
        for data in ({"state": "stock"}, {"accepted_at": None}, {"lab_revision": 1}):
            with self.assertRaises(ValidationError):
                services.update_pallet(self.lab, pallet.pk, data, pallet.revision)


class MovementTests(ServiceFixtures, TestCase):
    def test_receive_place_move_and_issue_whole_pallet_preserve_history(self):
        pallet = self.stock()
        self.assertEqual(pallet.location, self.temporary)
        self.assertIsNotNone(pallet.accepted_at)
        pallet = services.move_pallet(self.driver, pallet.pk, self.slot.pk)
        self.assertEqual(pallet.slot_id, self.slot.pk)
        pallet = services.move_pallet(self.driver, pallet.pk, self.other_slot.pk)
        self.assertFalse(Pallet.objects.filter(slot=self.slot).exists())
        pallet = services.issue_pallet(
            self.driver, pallet.pk, self.line.pk, "Паперове замовлення 7"
        )
        self.assertEqual(pallet.state, Pallet.State.ISSUED)
        self.assertIsNone(pallet.slot_id)
        self.assertEqual(pallet.location_id, self.line.pk)
        self.assertEqual(pallet.sheet_count, 100)
        self.assertEqual(Pallet.objects.filter(state=Pallet.State.STOCK).count(), 0)
        self.assertEqual(
            list(pallet.operations.order_by("pk").values_list("kind", flat=True)),
            ["receive", "place", "move", "issue"],
        )
        first = pallet.operations.order_by("pk").first()
        self.assertIsNone(first.from_location_id)
        self.assertEqual(first.actor_id, self.driver.pk)

    def test_direct_issue_needs_no_rack_or_flip_and_temporary_zone_holds_many(self):
        first = self.stock()
        second = self.stock("4421")
        self.assertEqual(Pallet.objects.filter(location=self.temporary).count(), 2)
        services.issue_pallet(self.driver, first.pk, self.line.pk, "Паперове замовлення")
        self.assertEqual(first.operations.count(), 2)
        self.assertEqual(second.state, Pallet.State.STOCK)

    def test_invalid_transitions_and_partial_issue_leave_state_and_history_unchanged(self):
        pallet = self.draft()
        with self.assertRaises(ValidationError):
            services.receive_pallet(self.driver, pallet.pk)
        services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        services.confirm_label(self.lab, pallet.pk, pallet.revision)
        pallet = services.receive_pallet(self.driver, pallet.pk)
        with self.assertRaises(ValidationError):
            services.receive_pallet(self.driver, pallet.pk)
        with self.assertRaises(ValidationError):
            services.issue_pallet(self.driver, pallet.pk, self.line.pk, "Підстава", sheet_count=50)
        with self.assertRaises(ValidationError):
            services.issue_pallet(self.driver, pallet.pk, self.line.pk, " ")
        with self.assertRaises(ValidationError):
            services.issue_pallet(self.driver, pallet.pk, self.slot.pk, "Підстава")
        pallet.refresh_from_db()
        self.assertEqual(pallet.state, Pallet.State.STOCK)
        self.assertEqual(pallet.operations.count(), 1)
        services.issue_pallet(self.driver, pallet.pk, self.line.pk, "Підстава")
        for action in (
            lambda: services.issue_pallet(self.driver, pallet.pk, self.line.pk, "Підстава"),
            lambda: services.move_pallet(self.driver, pallet.pk, self.slot.pk),
            lambda: services.receive_pallet(self.driver, pallet.pk),
        ):
            with self.assertRaises(ValidationError):
                action()
        self.assertEqual(pallet.operations.count(), 2)

    def test_issue_and_receive_recheck_current_confirmations(self):
        pallet = self.ready()
        Pallet.objects.filter(pk=pallet.pk).update(label_revision=None)
        with self.assertRaises(ValidationError):
            services.receive_pallet(self.driver, pallet.pk)
        Pallet.objects.filter(pk=pallet.pk).update(label_revision=pallet.revision)
        services.receive_pallet(self.driver, pallet.pk)
        Pallet.objects.filter(pk=pallet.pk).update(lab_revision=None)
        with self.assertRaises(ValidationError):
            services.issue_pallet(self.driver, pallet.pk, self.line.pk, "Підстава")
        self.assertEqual(pallet.operations.count(), 1)

    def test_occupied_slot_is_rejected_and_unique_constraint_enforces_capacity(self):
        first = self.stock()
        second = self.stock("4421")
        services.move_pallet(self.driver, first.pk, self.slot.pk)
        with self.assertRaises(ValidationError):
            services.move_pallet(self.driver, second.pk, self.slot.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.filter(pk=second.pk).update(location=self.slot, slot=self.slot)
        second.refresh_from_db()
        self.assertEqual(second.location_id, self.temporary.pk)
        self.assertEqual(second.operations.count(), 1)

    def test_flip_records_fact_without_movement_or_unapproved_ordering(self):
        pallet = self.draft()
        services.flip_pallet(self.driver, pallet.pk)
        self.assertEqual(pallet.operations.count(), 1)
        self.assertEqual(pallet.operations.first().kind, Operation.Kind.FLIP)
        pallet.refresh_from_db()
        self.assertIsNone(pallet.location_id)
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertEqual(pallet.sheet_count, 100)
        top = self.draft("4421", position=Pallet.Position.TOP)
        with self.assertRaises(ValidationError):
            services.flip_pallet(self.driver, top.pk)

    def test_accepted_card_is_immutable_and_only_unlinked_draft_is_deletable(self):
        pallet = self.stock()
        for action in (
            lambda: services.update_pallet(self.lab, pallet.pk, {"decor": "X"}, pallet.revision),
            lambda: services.confirm_lab(self.lab, pallet.pk, pallet.revision),
            lambda: services.confirm_label(self.lab, pallet.pk, pallet.revision),
            lambda: services.delete_pallet(self.lab, pallet.pk, pallet.revision),
        ):
            with self.assertRaises(ValidationError):
                action()
        draft = self.draft("4421")
        services.delete_pallet(self.lab, draft.pk, draft.revision)
        self.assertFalse(Pallet.objects.filter(pk=draft.pk).exists())
        linked = self.draft("4422")
        services.flip_pallet(self.driver, linked.pk)
        with self.assertRaises(ValidationError):
            services.delete_pallet(self.lab, linked.pk, linked.revision)
        request_linked = self.draft("4423")
        IssueRequest.objects.create(
            pallet=request_linked, target_line=self.line, created_by=self.operator
        )
        with self.assertRaises(ValidationError):
            services.delete_pallet(self.lab, request_linked.pk, request_linked.revision)

    def test_history_failure_rolls_back_move_and_receive(self):
        pallet = self.stock()
        with patch(
            "swiss_krono_vits.services.Operation.objects.create", side_effect=RuntimeError("fault")
        ):
            with self.assertRaises(RuntimeError):
                services.move_pallet(self.driver, pallet.pk, self.slot.pk)
        pallet.refresh_from_db()
        self.assertEqual(pallet.location_id, self.temporary.pk)
        self.assertIsNone(pallet.slot_id)
        self.assertEqual(pallet.operations.count(), 1)
        ready = self.ready("4421")
        with patch(
            "swiss_krono_vits.services.Operation.objects.create", side_effect=RuntimeError("fault")
        ):
            with self.assertRaises(RuntimeError):
                services.receive_pallet(self.driver, ready.pk)
        ready.refresh_from_db()
        self.assertEqual(ready.state, Pallet.State.READY)
        self.assertIsNone(ready.accepted_at)
        self.assertIsNone(ready.location_id)
        self.assertEqual(ready.operations.count(), 0)


class RequestTests(ServiceFixtures, TestCase):
    def test_request_fulfillment_is_atomic_whole_pallet_issue(self):
        pallet = self.stock()
        request = services.create_request(self.operator, pallet.pk, self.line.pk)
        with self.assertRaises(ValidationError):
            services.create_request(self.operator, pallet.pk, self.second_line.pk)
        with self.assertRaises(ValidationError):
            services.issue_pallet(self.driver, pallet.pk, self.second_line.pk, "Паперове")
        request = services.fulfill_request(self.driver, request.pk)
        pallet.refresh_from_db()
        self.assertEqual(request.status, IssueRequest.Status.FULFILLED)
        self.assertEqual(request.closed_by_id, self.driver.pk)
        self.assertEqual(pallet.state, Pallet.State.ISSUED)
        self.assertEqual(pallet.location_id, self.line.pk)
        self.assertEqual(request.operation.pallet_id, pallet.pk)
        for action in (
            lambda: services.fulfill_request(self.driver, request.pk),
            lambda: services.cancel_request(self.operator, request.pk),
        ):
            with self.assertRaises(ValidationError):
                action()

    def test_cancel_own_new_request_has_no_physical_effect_and_cannot_reopen(self):
        pallet = self.stock()
        request = services.create_request(self.operator, pallet.pk, self.line.pk)
        stranger = get_user_model().objects.create_user("stranger")
        stranger.groups.add(Group.objects.get(name=OPERATOR))
        with self.assertRaises(PermissionDenied):
            services.cancel_request(stranger, request.pk)
        request = services.cancel_request(self.operator, request.pk)
        self.assertEqual(request.status, IssueRequest.Status.CANCELLED)
        self.assertEqual(pallet.operations.count(), 1)
        pallet.refresh_from_db()
        self.assertEqual(pallet.location_id, self.temporary.pk)
        self.assertEqual(pallet.state, Pallet.State.STOCK)
        for action in (
            lambda: services.fulfill_request(self.driver, request.pk),
            lambda: services.cancel_request(self.operator, request.pk),
        ):
            with self.assertRaises(ValidationError):
                action()
        replacement = services.create_request(self.operator, pallet.pk, self.second_line.pk)
        self.assertNotEqual(replacement.pk, request.pk)

    def test_request_requires_stock_and_supported_line_and_db_forbids_duplicate(self):
        pallet = self.draft()
        with self.assertRaises(ValidationError):
            services.create_request(self.operator, pallet.pk, self.line.pk)
        stock = self.stock("4421")
        with self.assertRaises(ValidationError):
            services.create_request(self.operator, stock.pk, self.slot.pk)
        services.create_request(self.operator, stock.pk, self.line.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            IssueRequest.objects.create(
                pallet=stock, target_line=self.second_line, created_by=self.operator
            )

    def test_failure_after_request_status_update_rolls_back_everything(self):
        pallet = self.stock()
        services.move_pallet(self.driver, pallet.pk, self.slot.pk)
        request = services.create_request(self.operator, pallet.pk, self.line.pk)
        with patch(
            "swiss_krono_vits.services.Operation.objects.create", side_effect=RuntimeError("fault")
        ):
            with self.assertRaises(RuntimeError):
                services.fulfill_request(self.driver, request.pk)
        request.refresh_from_db()
        pallet.refresh_from_db()
        self.assertEqual(request.status, IssueRequest.Status.NEW)
        self.assertIsNone(request.closed_at)
        self.assertEqual(pallet.state, Pallet.State.STOCK)
        self.assertEqual(pallet.slot_id, self.slot.pk)
        self.assertEqual(pallet.location_id, self.slot.pk)
        self.assertEqual(pallet.operations.count(), 2)


class PostgreSQLConcurrencyTests(ServiceFixtures, TransactionTestCase):
    """Real independent PostgreSQL connections start concurrently through a barrier."""

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("Конкурентні перевірки потребують PostgreSQL.")
        super().setUp()

    def race(self, *actions):
        barrier = Barrier(len(actions))

        def worker(action):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                try:
                    action()
                    return backend_pid, "ok"
                except ValidationError:
                    return backend_pid, "rejected"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            results = list(pool.map(worker, actions))
        self.assertEqual(len({pid for pid, _ in results}), len(actions))
        return [result for _, result in results]

    def assert_one_success(self, *actions):
        self.assertCountEqual(self.race(*actions), ["ok", "rejected"])

    def test_two_pallets_cannot_take_same_slot(self):
        first = self.stock()
        second = self.stock("4421")
        self.assert_one_success(
            lambda: services.move_pallet(self.driver, first.pk, self.slot.pk),
            lambda: services.move_pallet(self.driver, second.pk, self.slot.pk),
        )
        self.assertEqual(Pallet.objects.filter(slot=self.slot).count(), 1)
        self.assertEqual(Operation.objects.filter(kind=Operation.Kind.PLACE).count(), 1)

    def test_double_receive_has_one_history_entry(self):
        pallet = self.ready()
        self.assert_one_success(
            lambda: services.receive_pallet(self.driver, pallet.pk),
            lambda: services.receive_pallet(self.driver, pallet.pk),
        )
        self.assertEqual(pallet.operations.count(), 1)

    def test_double_issue_has_one_success(self):
        pallet = self.stock()
        self.assert_one_success(
            lambda: services.issue_pallet(self.driver, pallet.pk, self.line.pk, "Перше замовлення"),
            lambda: services.issue_pallet(
                self.driver, pallet.pk, self.second_line.pk, "Друге замовлення"
            ),
        )
        self.assertEqual(pallet.operations.filter(kind=Operation.Kind.ISSUE).count(), 1)

    def test_duplicate_open_requests_have_one_success(self):
        pallet = self.stock()
        self.assert_one_success(
            lambda: services.create_request(self.operator, pallet.pk, self.line.pk),
            lambda: services.create_request(self.operator, pallet.pk, self.second_line.pk),
        )
        self.assertEqual(pallet.requests.filter(status=IssueRequest.Status.NEW).count(), 1)

    def test_direct_issue_cannot_race_past_new_request(self):
        pallet = self.stock()
        self.assert_one_success(
            lambda: services.create_request(self.operator, pallet.pk, self.line.pk),
            lambda: services.issue_pallet(self.driver, pallet.pk, self.line.pk, "Паперове"),
        )
        pallet.refresh_from_db()
        if pallet.state == Pallet.State.ISSUED:
            self.assertFalse(pallet.requests.exists())
        else:
            self.assertEqual(pallet.requests.filter(status=IssueRequest.Status.NEW).count(), 1)
            self.assertEqual(pallet.operations.count(), 1)

    def test_fulfill_and_cancel_have_only_one_terminal_transition(self):
        pallet = self.stock()
        request = services.create_request(self.operator, pallet.pk, self.line.pk)
        self.assert_one_success(
            lambda: services.fulfill_request(self.driver, request.pk),
            lambda: services.cancel_request(self.operator, request.pk),
        )
        request.refresh_from_db()
        pallet.refresh_from_db()
        if request.status == IssueRequest.Status.FULFILLED:
            self.assertEqual(pallet.state, Pallet.State.ISSUED)
            self.assertEqual(pallet.operations.count(), 2)
        else:
            self.assertEqual(request.status, IssueRequest.Status.CANCELLED)
            self.assertEqual(pallet.state, Pallet.State.STOCK)
            self.assertEqual(pallet.operations.count(), 1)

    def test_parallel_edit_never_leaves_stale_label_confirmation(self):
        pallet = self.draft()
        services.confirm_lab(self.lab, pallet.pk, pallet.revision)
        results = self.race(
            lambda: services.update_pallet(
                self.lab, pallet.pk, {"saturation": 91}, pallet.revision
            ),
            lambda: services.confirm_label(self.lab, pallet.pk, pallet.revision),
        )
        self.assertIn("ok", results)
        pallet.refresh_from_db()
        self.assertEqual(pallet.saturation, 91)
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertFalse(label_is_current(pallet))

    def test_confirmation_waiting_on_edit_rejects_stale_revision(self):
        pallet = self.ready()
        started = Event()

        def confirm():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_pid = cursor.fetchone()[0]
                started.set()
                try:
                    services.confirm_label(self.lab, pallet.pk, pallet.revision)
                    return backend_pid, True
                except ValidationError:
                    return backend_pid, False
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                Pallet.objects.select_for_update().get(pk=pallet.pk)
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    editor_pid = cursor.fetchone()[0]
                future = executor.submit(confirm)
                self.assertTrue(started.wait(timeout=5))
                services.update_pallet(self.lab, pallet.pk, {"moisture": 5}, pallet.revision)
            confirmer_pid, succeeded = future.result(timeout=15)
            self.assertNotEqual(editor_pid, confirmer_pid)
            self.assertFalse(succeeded)
        pallet.refresh_from_db()
        self.assertEqual(pallet.state, Pallet.State.DRAFT)
        self.assertIsNone(pallet.label_confirmed_at)
