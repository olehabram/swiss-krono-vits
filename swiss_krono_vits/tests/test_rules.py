from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase

from swiss_krono_vits.rules import (
    analysis_reasons,
    lab_is_current,
    label_is_current,
    readiness_reasons,
)


def ready(**overrides):
    data = {
        "saturation": 0,
        "moisture": 1,
        "resin": 2,
        "bstage": 3,
        "revision": 2,
        "lab_revision": 2,
        "label_revision": 2,
        "lab_confirmed_at": datetime.now(timezone.utc),
        "label_confirmed_at": datetime.now(timezone.utc),
        "lab_confirmed_by_id": 1,
        "label_confirmed_by_id": 1,
        "state": "ready",
        "accepted_at": None,
    }
    return SimpleNamespace(**(data | overrides))


class ReadinessRulesTests(TestCase):
    def test_ready_pallet_can_be_received_without_request(self):
        self.assertEqual(readiness_reasons(ready()), [])

    def test_every_missing_analysis_and_confirmation_is_reported(self):
        pallet = ready(saturation=None, moisture=None, resin=None, bstage=None)
        self.assertEqual(len(readiness_reasons(pallet)), 6)

    def test_filled_analyses_do_not_imply_confirmation(self):
        pallet = ready(lab_confirmed_by_id=None, label_confirmed_at=None)
        self.assertFalse(lab_is_current(pallet))
        self.assertFalse(label_is_current(pallet))
        self.assertEqual(len(readiness_reasons(pallet)), 2)

    def test_stale_lab_or_label_revision_is_not_current(self):
        self.assertFalse(lab_is_current(ready(lab_revision=1)))
        self.assertFalse(label_is_current(ready(label_revision=1)))

    def test_known_values_are_checked_without_invented_quality_limits(self):
        self.assertEqual(analysis_reasons(ready(saturation=-10, moisture=0)), [])
        self.assertEqual(len(analysis_reasons(ready(saturation=float("nan")))), 1)

    def test_acceptance_rejects_other_states_and_previously_received_pallet(self):
        for state in ("draft", "stock", "issued"):
            self.assertTrue(readiness_reasons(ready(state=state)))
        self.assertTrue(readiness_reasons(ready(accepted_at=datetime.now(timezone.utc))))

    def test_issue_requires_stock_and_cannot_bypass_open_request(self):
        self.assertTrue(readiness_reasons(ready(), "issue"))
        self.assertEqual(readiness_reasons(ready(state="stock"), "issue"), [])
        self.assertTrue(readiness_reasons(ready(state="stock"), "issue", has_open_request=True))

    def test_only_new_request_can_be_fulfilled(self):
        pallet = ready(state="stock")
        self.assertEqual(readiness_reasons(pallet, "issue", True, "new"), [])
        for status in ("fulfilled", "cancelled"):
            self.assertTrue(readiness_reasons(pallet, "issue", True, status))

    def test_unknown_operation_is_rejected(self):
        self.assertTrue(readiness_reasons(ready(), "return"))
