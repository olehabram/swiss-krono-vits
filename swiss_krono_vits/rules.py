"""Pure accounting rules. No database, HTTP request or laboratory quality thresholds."""

from decimal import Decimal, InvalidOperation

ANALYSES = (
    ("saturation", "насичення"),
    ("moisture", "вологість"),
    ("resin", "вміст смол"),
    ("bstage", "бістейдж"),
)


def analysis_reasons(pallet):
    reasons = []
    for field, title in ANALYSES:
        value = getattr(pallet, field)
        if value is None or value == "":
            reasons.append(f"Не внесено показник «{title}».")
            continue
        try:
            finite = Decimal(str(value)).is_finite()
        except InvalidOperation, ValueError:
            finite = False
        if not finite:
            reasons.append(f"Показник «{title}» має бути скінченним числом.")
    return reasons


def lab_is_current(pallet):
    return bool(
        not analysis_reasons(pallet)
        and pallet.lab_revision == pallet.revision
        and pallet.lab_confirmed_at is not None
        and pallet.lab_confirmed_by_id is not None
    )


def label_is_current(pallet):
    return bool(
        lab_is_current(pallet)
        and pallet.label_revision == pallet.revision
        and pallet.label_confirmed_at is not None
        and pallet.label_confirmed_by_id is not None
    )


def readiness_reasons(pallet, operation="receive", has_open_request=False, request_status=None):
    reasons = analysis_reasons(pallet)
    if not lab_is_current(pallet):
        reasons.append("Актуальні лабораторні результати не підтверджені.")
    if not label_is_current(pallet):
        reasons.append("Актуальну фізичну бірку не підтверджено.")
    if operation == "receive":
        if pallet.state != "ready" or pallet.accepted_at is not None:
            reasons.append("Приймання доступне лише для ще не прийнятої готової палети.")
    elif operation == "issue":
        if pallet.state != "stock":
            reasons.append("Видача доступна лише для палети у стані «На складі».")
        if request_status is not None and request_status != "new":
            reasons.append("Виконати можна лише нову заявку.")
        elif has_open_request and request_status is None:
            reasons.append("Палета має відкриту заявку – видайте її через виконання заявки.")
    else:
        reasons.append("Невідомий тип перевірки готовності.")
    return reasons
