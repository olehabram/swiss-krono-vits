"""All business writes pass through atomic, role-checked service operations."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import IssueRequest, Location, Operation, Pallet
from .roles import DRIVER, LAB, OPERATOR, require_role
from .rules import ANALYSES, analysis_reasons, lab_is_current, label_is_current, readiness_reasons

ANALYSIS_FIELDS = tuple(field for field, _ in ANALYSES) + tuple(
    f"{field}_unit" for field, _ in ANALYSES
)
EDITABLE_FIELDS = (
    "number",
    "decor",
    "position",
    "sheet_count",
    "grammage",
    "grammage_unit",
    "line_speed",
    "line_speed_unit",
    "production_operator",
    *ANALYSIS_FIELDS,
)


def _locked_pallet(pallet_id):
    try:
        return Pallet.objects.select_for_update().get(pk=pallet_id)
    except Pallet.DoesNotExist as exc:
        raise ValidationError("Палету вже видалено або вона не існує.") from exc


def _check_revision(pallet, expected_revision):
    try:
        matches = int(expected_revision) == pallet.revision
    except TypeError, ValueError:
        matches = False
    if not matches:
        raise ValidationError("Картку вже змінено. Оновіть сторінку та перевірте актуальні дані.")


def _require_editable(pallet):
    if pallet.accepted_at is not None or pallet.state not in {
        Pallet.State.DRAFT,
        Pallet.State.READY,
    }:
        raise ValidationError("Після першого приймання виробничі дані й аналізи не редагуються.")


def _clear_lab(pallet):
    pallet.lab_revision = None
    pallet.lab_confirmed_by = None
    pallet.lab_confirmed_at = None


def _clear_label(pallet):
    pallet.label_revision = None
    pallet.label_confirmed_by = None
    pallet.label_confirmed_at = None


def _set_preacceptance_state(pallet):
    pallet.state = Pallet.State.READY if label_is_current(pallet) else Pallet.State.DRAFT


def _normalise_data(data):
    unknown = set(data) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValidationError("Спроба змінити службові поля картки відхилена.")
    cleaned = dict(data)
    for field, value in cleaned.items():
        if isinstance(value, str):
            cleaned[field] = value.strip()
    if "sheet_count" in cleaned:
        value = cleaned["sheet_count"]
        try:
            integer = not isinstance(value, bool) and str(value).strip() == str(int(value))
        except TypeError, ValueError, OverflowError:
            integer = False
        if not integer:
            raise ValidationError({"sheet_count": "Укажіть додатну цілу кількість аркушів."})
    return cleaned


def _save_card(pallet):
    pallet.full_clean()
    try:
        # Savepoint keeps the caller transaction usable after a uniqueness race.
        with transaction.atomic():
            pallet.save()
    except IntegrityError as exc:
        raise ValidationError({"number": "Палета з таким номером уже існує."}) from exc


@transaction.atomic
def create_pallet(actor, data):
    require_role(actor, LAB)
    pallet = Pallet(created_by=actor, **_normalise_data(data))
    _save_card(pallet)
    return pallet


@transaction.atomic
def update_pallet(actor, pallet_id, data, expected_revision):
    require_role(actor, LAB)
    pallet = _locked_pallet(pallet_id)
    _check_revision(pallet, expected_revision)
    _require_editable(pallet)
    data = _normalise_data(data)
    previous = {field: getattr(pallet, field) for field in data}
    lab_was_current = lab_is_current(pallet)
    for field, value in data.items():
        setattr(pallet, field, value)
    # Normalise field types before comparison (Decimal('1') and '1.0000' are identical data).
    pallet.full_clean()
    changed = {field for field in data if previous[field] != getattr(pallet, field)}
    if not changed:
        return pallet
    pallet.revision += 1
    if changed.intersection(ANALYSIS_FIELDS):
        _clear_lab(pallet)
    elif lab_was_current:
        # Existing confirmation continues to cover the unchanged analysis values and units.
        pallet.lab_revision = pallet.revision
    _clear_label(pallet)
    _set_preacceptance_state(pallet)
    _save_card(pallet)
    return pallet


@transaction.atomic
def confirm_lab(actor, pallet_id, expected_revision):
    require_role(actor, LAB)
    pallet = _locked_pallet(pallet_id)
    _check_revision(pallet, expected_revision)
    _require_editable(pallet)
    reasons = analysis_reasons(pallet)
    if reasons:
        raise ValidationError(reasons)
    if not lab_is_current(pallet):
        pallet.lab_revision = pallet.revision
        pallet.lab_confirmed_by = actor
        pallet.lab_confirmed_at = timezone.now()
        _clear_label(pallet)
    _set_preacceptance_state(pallet)
    pallet.save()
    return pallet


@transaction.atomic
def confirm_label(actor, pallet_id, expected_revision):
    require_role(actor, LAB)
    pallet = _locked_pallet(pallet_id)
    _check_revision(pallet, expected_revision)
    _require_editable(pallet)
    if not lab_is_current(pallet):
        raise ValidationError("Спочатку підтвердьте всі актуальні лабораторні результати.")
    if not label_is_current(pallet):
        pallet.label_revision = pallet.revision
        pallet.label_confirmed_by = actor
        pallet.label_confirmed_at = timezone.now()
    _set_preacceptance_state(pallet)
    pallet.save()
    return pallet


@transaction.atomic
def delete_pallet(actor, pallet_id, expected_revision):
    require_role(actor, LAB)
    pallet = _locked_pallet(pallet_id)
    _check_revision(pallet, expected_revision)
    if (
        pallet.state != Pallet.State.DRAFT
        or pallet.accepted_at is not None
        or pallet.operations.exists()
        or pallet.requests.exists()
    ):
        raise ValidationError("Можна видалити лише чернетку без приймання, операцій і заявок.")
    pallet.delete()


def _location(location_id, kinds):
    try:
        location = Location.objects.select_for_update().get(pk=location_id)
    except (Location.DoesNotExist, TypeError, ValueError) as exc:
        raise ValidationError("Оберіть наявне місце призначення.") from exc
    if location.kind not in kinds:
        raise ValidationError("Цей тип місця недоступний для обраної операції.")
    if location.kind == Location.Kind.LINE and location.code not in {"3", "4", "8"}:
        raise ValidationError("Доступні лише лінії ламінату №3, №4 та №8.")
    return location


def _check_stock(pallet):
    if pallet.state != Pallet.State.STOCK:
        raise ValidationError("Ця операція доступна лише для палети у стані «На складі».")


def _save_movement(pallet, actor, kind, destination, note="", issue_request=None):
    previous = pallet.location
    pallet.location = destination
    pallet.slot = destination if destination and destination.kind == Location.Kind.SLOT else None
    pallet.full_clean()
    try:
        with transaction.atomic():
            pallet.save()
            Operation.objects.create(
                pallet=pallet,
                kind=kind,
                actor=actor,
                from_location=previous,
                to_location=destination,
                note=note.strip(),
                request=issue_request,
            )
    except IntegrityError as exc:
        raise ValidationError(
            "Місце вже зайнято або операцію виконано іншим користувачем."
        ) from exc


@transaction.atomic
def receive_pallet(actor, pallet_id):
    require_role(actor, DRIVER)
    pallet = _locked_pallet(pallet_id)
    reasons = readiness_reasons(pallet, "receive")
    if reasons:
        raise ValidationError(reasons)
    try:
        temporary = Location.objects.select_for_update().get(kind=Location.Kind.TEMP)
    except Location.DoesNotExist as exc:
        raise ValidationError("Тимчасову зону ще не налаштовано.") from exc
    pallet.state = Pallet.State.STOCK
    pallet.accepted_at = timezone.now()
    _save_movement(pallet, actor, Operation.Kind.RECEIVE, temporary)
    return pallet


@transaction.atomic
def move_pallet(actor, pallet_id, location_id, note=""):
    require_role(actor, DRIVER)
    pallet = _locked_pallet(pallet_id)
    _check_stock(pallet)
    destination = _location(location_id, {Location.Kind.TEMP, Location.Kind.SLOT})
    if pallet.location_id == destination.pk:
        raise ValidationError("Палета вже перебуває в обраному місці.")
    if destination.kind == Location.Kind.SLOT:
        if Pallet.objects.filter(slot=destination).exclude(pk=pallet.pk).exists():
            raise ValidationError("Адресне палетомісце вже зайняте іншою палетою.")
    kind = (
        Operation.Kind.PLACE
        if pallet.location.kind == Location.Kind.TEMP and destination.kind == Location.Kind.SLOT
        else Operation.Kind.MOVE
    )
    _save_movement(pallet, actor, kind, destination, note)
    return pallet


@transaction.atomic
def flip_pallet(actor, pallet_id, note=""):
    require_role(actor, DRIVER)
    pallet = _locked_pallet(pallet_id)
    if pallet.position != Pallet.Position.BOTTOM:
        raise ValidationError("Переворот застосовується лише до палети «Низ».")
    # No unapproved acceptance/storage/issue ordering rule is imposed on this physical event.
    Operation.objects.create(
        pallet=pallet,
        kind=Operation.Kind.FLIP,
        actor=actor,
        from_location=pallet.location,
        to_location=pallet.location,
        note=note.strip(),
    )
    return pallet


def _issue(pallet, actor, line_id, note, issue_request=None, sheet_count=None):
    # Every operation that creates, cancels, or fulfills a request holds this same pallet lock.
    open_request = (
        IssueRequest.objects.select_for_update()
        .filter(pallet=pallet, status=IssueRequest.Status.NEW)
        .first()
    )
    reasons = readiness_reasons(
        pallet,
        "issue",
        has_open_request=open_request is not None,
        request_status=issue_request.status if issue_request else None,
    )
    if sheet_count is not None:
        try:
            whole = int(sheet_count) == pallet.sheet_count and str(sheet_count) == str(
                int(sheet_count)
            )
        except TypeError, ValueError, OverflowError:
            whole = False
        if not whole:
            reasons.append("Дозволено видавати лише цілу палету з усіма її аркушами.")
    if issue_request:
        if open_request is None or open_request.pk != issue_request.pk:
            reasons.append("Ця заявка вже не є відкритою заявкою палети.")
    elif not note or not note.strip():
        reasons.append("Укажіть у примітці підставу видачі за паперовим замовленням.")
    if reasons:
        raise ValidationError(reasons)
    line = _location(line_id, {Location.Kind.LINE})
    pallet.state = Pallet.State.ISSUED
    if issue_request:
        issue_request.status = IssueRequest.Status.FULFILLED
        issue_request.closed_by = actor
        issue_request.closed_at = timezone.now()
        issue_request.save(update_fields=["status", "closed_by", "closed_at"])
    _save_movement(pallet, actor, Operation.Kind.ISSUE, line, note, issue_request)
    return pallet


@transaction.atomic
def issue_pallet(actor, pallet_id, line_id, note, sheet_count=None):
    require_role(actor, DRIVER)
    pallet = _locked_pallet(pallet_id)
    return _issue(pallet, actor, line_id, note, sheet_count=sheet_count)


@transaction.atomic
def create_request(actor, pallet_id, line_id):
    require_role(actor, OPERATOR)
    pallet = _locked_pallet(pallet_id)
    _check_stock(pallet)
    if (
        IssueRequest.objects.select_for_update()
        .filter(pallet=pallet, status=IssueRequest.Status.NEW)
        .exists()
    ):
        raise ValidationError("Для цієї палети вже є відкрита заявка.")
    line = _location(line_id, {Location.Kind.LINE})
    try:
        with transaction.atomic():
            issue_request = IssueRequest.objects.create(
                pallet=pallet, target_line=line, created_by=actor
            )
    except IntegrityError as exc:
        raise ValidationError("Для цієї палети вже створено відкриту заявку.") from exc
    return issue_request


def _locked_request(request_id):
    # A non-locking ID lookup is safe: the relation is immutable and requests cannot be deleted.
    try:
        pallet_id = IssueRequest.objects.values_list("pallet_id", flat=True).get(pk=request_id)
    except IssueRequest.DoesNotExist as exc:
        raise ValidationError("Заявку не знайдено.") from exc
    pallet = _locked_pallet(pallet_id)
    issue_request = IssueRequest.objects.select_for_update().get(pk=request_id)
    if issue_request.status != IssueRequest.Status.NEW:
        raise ValidationError("Заявку вже виконано або скасовано. Оновіть сторінку.")
    return pallet, issue_request


@transaction.atomic
def fulfill_request(actor, request_id, sheet_count=None):
    require_role(actor, DRIVER)
    pallet, issue_request = _locked_request(request_id)
    _issue(
        pallet,
        actor,
        issue_request.target_line_id,
        f"Виконання електронної заявки №{issue_request.pk}",
        issue_request=issue_request,
        sheet_count=sheet_count,
    )
    return issue_request


@transaction.atomic
def cancel_request(actor, request_id):
    require_role(actor, OPERATOR)
    _, issue_request = _locked_request(request_id)
    if issue_request.created_by_id != actor.pk:
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied("Можна скасувати лише власну нову заявку.")
    issue_request.status = IssueRequest.Status.CANCELLED
    issue_request.closed_by = actor
    issue_request.closed_at = timezone.now()
    issue_request.save(update_fields=["status", "closed_by", "closed_at"])
    return issue_request
