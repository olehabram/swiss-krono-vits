"""Server-rendered screens; validated commands are executed through services."""

from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from . import rules, services
from .forms import IssueForm, MoveForm, NoteForm, PalletForm, RequestForm, RevisionForm
from .models import IssueRequest, Location, Operation, Pallet
from .roles import DRIVER, LAB, OPERATOR, can_view, require_role


def business_access(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not can_view(request.user):
            raise PermissionDenied("Для доступу потрібна бізнес-роль.")
        return view(request, *args, **kwargs)

    return wrapped


def add_service_errors(form, error):
    if hasattr(error, "message_dict"):
        for field, errors in error.message_dict.items():
            for message in errors:
                form.add_error(field if field in form.fields else None, message)
    else:
        for message in error.messages:
            form.add_error(None, message)


def _pallet_list(request, stock_only=False):
    pallets = Pallet.objects.select_related("location").order_by("-pk")
    if stock_only:
        pallets = pallets.filter(state=Pallet.State.STOCK)
    filters = {
        name: request.GET.get(name, "").strip()
        for name in ("q", "decor", "position", "state", "location")
    }
    if filters["q"]:
        pallets = pallets.filter(number__icontains=filters["q"])
    if filters["decor"]:
        pallets = pallets.filter(decor__icontains=filters["decor"])
    if filters["position"] in Pallet.Position.values:
        pallets = pallets.filter(position=filters["position"])
    if not stock_only and filters["state"] in Pallet.State.values:
        pallets = pallets.filter(state=filters["state"])
    if filters["location"].isdigit():
        pallets = pallets.filter(location_id=int(filters["location"]))
    totals = pallets.aggregate(pallet_count=Count("id"), sheet_total=Sum("sheet_count"))
    stock_totals = pallets.filter(state=Pallet.State.STOCK).aggregate(
        pallet_count=Count("id"), sheet_total=Sum("sheet_count")
    )
    page = Paginator(pallets, 25).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "swiss_krono_vits/pallet_list.html",
        {
            "page_obj": page,
            "totals": totals,
            "stock_totals": stock_totals,
            "stock_only": stock_only,
            "filters": filters,
            "locations": Location.objects.all(),
            "states": Pallet.State.choices,
            "positions": Pallet.Position.choices,
            "querystring": query.urlencode(),
            "nav": "stock" if stock_only else "pallets",
            "reset_url": reverse(
                "swiss_krono_vits:stock_list" if stock_only else "swiss_krono_vits:pallet_list"
            ),
        },
    )


@business_access
@require_http_methods(["GET"])
def pallet_list(request):
    return _pallet_list(request)


@business_access
@require_http_methods(["GET"])
def stock_list(request):
    return _pallet_list(request, stock_only=True)


@business_access
@require_http_methods(["GET"])
def pallet_detail(request, pk):
    pallet = get_object_or_404(
        Pallet.objects.select_related("location", "lab_confirmed_by", "label_confirmed_by"), pk=pk
    )
    open_request = pallet.requests.filter(status=IssueRequest.Status.NEW).first()
    operation = "issue" if pallet.state == Pallet.State.STOCK else "receive"
    reasons = rules.readiness_reasons(
        pallet, operation=operation, has_open_request=bool(open_request)
    )
    return render(
        request,
        "swiss_krono_vits/pallet_detail.html",
        {
            "pallet": pallet,
            "open_request": open_request,
            "readiness_reasons": reasons,
            "analysis_reasons": rules.analysis_reasons(pallet),
            "lab_current": rules.lab_is_current(pallet),
            "label_current": rules.label_is_current(pallet),
            "operations": pallet.operations.select_related(
                "actor", "from_location", "to_location", "request"
            ).order_by("-occurred_at", "-pk"),
            "pallet_requests": pallet.requests.select_related("created_by", "target_line"),
            "nav": "pallets",
        },
    )


@business_access
@require_http_methods(["GET", "POST"])
def pallet_create(request):
    require_role(request.user, LAB)
    form = PalletForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        data = {
            key: value for key, value in form.cleaned_data.items() if key != "expected_revision"
        }
        try:
            pallet = services.create_pallet(request.user, data)
        except ValidationError as error:
            add_service_errors(form, error)
        else:
            messages.success(request, f"Чернетку палети №{pallet.number} створено.")
            return redirect("swiss_krono_vits:pallet_detail", pk=pallet.pk)
    return render(
        request,
        "swiss_krono_vits/pallet_form.html",
        {
            "form": form,
            "nav": "pallets",
            "editing": False,
            "return_url": reverse("swiss_krono_vits:pallet_list"),
        },
    )


@business_access
@require_http_methods(["GET", "POST"])
def pallet_edit(request, pk):
    require_role(request.user, LAB)
    pallet = get_object_or_404(Pallet, pk=pk)
    if pallet.accepted_at or pallet.state in (Pallet.State.STOCK, Pallet.State.ISSUED):
        raise PermissionDenied("Виробничу картку після приймання не можна змінювати.")
    form = PalletForm(request.POST if request.method == "POST" else None, instance=pallet)
    if request.method == "POST" and form.is_valid():
        data = {
            key: value for key, value in form.cleaned_data.items() if key != "expected_revision"
        }
        try:
            pallet = services.update_pallet(
                request.user, pk, data, form.cleaned_data["expected_revision"]
            )
        except ValidationError as error:
            add_service_errors(form, error)
        else:
            messages.success(request, "Картку збережено. Перевірте актуальність підтверджень.")
            return redirect("swiss_krono_vits:pallet_detail", pk=pallet.pk)
    return render(
        request,
        "swiss_krono_vits/pallet_form.html",
        {
            "form": form,
            "pallet": pallet,
            "nav": "pallets",
            "editing": True,
            "return_url": reverse("swiss_krono_vits:pallet_detail", args=[pk]),
        },
    )


ACTION_CONFIG = {
    "confirm-lab": (LAB, "Підтвердити аналізи", "Підтвердити аналізи", RevisionForm),
    "confirm-label": (LAB, "Підтвердити фізичну бірку", "Підтвердити бірку", RevisionForm),
    "delete": (LAB, "Видалити помилкову чернетку", "Видалити чернетку", RevisionForm),
    "receive": (DRIVER, "Прийняти палету", "Прийняти в тимчасову зону", forms.Form),
    "move": (DRIVER, "Розмістити або перемістити", "Зберегти переміщення", MoveForm),
    "flip": (DRIVER, "Зафіксувати переворот", "Зафіксувати переворот", NoteForm),
    "issue": (DRIVER, "Видати за паперовим замовленням", "Видати цілу палету", IssueForm),
    "request": (OPERATOR, "Замовити палету", "Створити заявку", RequestForm),
}


def _execute_pallet_action(request, pallet, action, data):
    actor, pk = request.user, pallet.pk
    if action == "confirm-lab":
        services.confirm_lab(actor, pk, data["expected_revision"])
    elif action == "confirm-label":
        services.confirm_label(actor, pk, data["expected_revision"])
    elif action == "delete":
        services.delete_pallet(actor, pk, data["expected_revision"])
    elif action == "receive":
        services.receive_pallet(actor, pk)
    elif action == "move":
        services.move_pallet(actor, pk, data["location"].pk, data["note"])
    elif action == "flip":
        services.flip_pallet(actor, pk, data["note"])
    elif action == "issue":
        services.issue_pallet(
            actor,
            pk,
            data["line"].pk,
            data["note"],
            sheet_count=request.POST.get("sheet_count") if "sheet_count" in request.POST else None,
        )
    elif action == "request":
        services.create_request(actor, pk, data["line"].pk)


@business_access
@require_http_methods(["GET", "POST"])
def pallet_action(request, pk, action):
    if action not in ACTION_CONFIG:
        raise Http404
    role, title, button, form_class = ACTION_CONFIG[action]
    require_role(request.user, role)
    pallet = get_object_or_404(Pallet.objects.select_related("location"), pk=pk)
    kwargs = {"pallet": pallet} if action == "move" else {}
    form = form_class(
        request.POST if request.method == "POST" else None,
        initial={"expected_revision": pallet.revision},
        **kwargs,
    )
    if request.method == "POST" and form.is_valid():
        try:
            _execute_pallet_action(request, pallet, action, form.cleaned_data)
        except ValidationError as error:
            add_service_errors(form, error)
        else:
            messages.success(request, "Дію успішно збережено.")
            if action == "delete":
                return redirect("swiss_krono_vits:pallet_list")
            return redirect("swiss_krono_vits:pallet_detail", pk=pk)
    return render(
        request,
        "swiss_krono_vits/action.html",
        {
            "form": form,
            "pallet": pallet,
            "action": action,
            "title": title,
            "button": button,
            "button_variant": "button-danger" if action == "delete" else "button-primary",
            "nav": "pallets",
            "lab_values": pallet.lab_values,
        },
    )


@business_access
@require_http_methods(["GET"])
def pallet_label(request, pk):
    require_role(request.user, LAB)
    pallet = get_object_or_404(Pallet.objects.select_related("lab_confirmed_by"), pk=pk)
    return render(
        request,
        "swiss_krono_vits/label.html",
        {"pallet": pallet, "lab_current": rules.lab_is_current(pallet), "nav": "pallets"},
    )


@business_access
@require_http_methods(["GET"])
def request_list(request):
    status = request.GET.get("status", IssueRequest.Status.NEW)
    requests = IssueRequest.objects.select_related("pallet", "target_line", "created_by")
    if status in IssueRequest.Status.values:
        requests = requests.filter(status=status)
    page = Paginator(requests.order_by("-created_at", "-pk"), 25).get_page(request.GET.get("page"))
    return render(
        request,
        "swiss_krono_vits/request_list.html",
        {
            "page_obj": page,
            "status": status,
            "statuses": IssueRequest.Status.choices,
            "nav": "requests",
            "querystring": f"status={status}"
            if status in (*IssueRequest.Status.values, "all")
            else "",
        },
    )


@business_access
@require_http_methods(["GET", "POST"])
def request_action(request, pk, action):
    if action not in ("fulfill", "cancel"):
        raise Http404
    require_role(request.user, DRIVER if action == "fulfill" else OPERATOR)
    issue_request = get_object_or_404(
        IssueRequest.objects.select_related("pallet", "target_line", "created_by"), pk=pk
    )
    if action == "cancel" and issue_request.created_by_id != request.user.pk:
        raise PermissionDenied("Можна скасувати лише власну заявку.")
    form = forms.Form(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            if action == "fulfill":
                services.fulfill_request(
                    request.user,
                    pk,
                    sheet_count=request.POST.get("sheet_count")
                    if "sheet_count" in request.POST
                    else None,
                )
            else:
                services.cancel_request(request.user, pk)
        except ValidationError as error:
            add_service_errors(form, error)
        else:
            messages.success(
                request, "Заявку виконано." if action == "fulfill" else "Заявку скасовано."
            )
            return redirect("swiss_krono_vits:request_list")
    return render(
        request,
        "swiss_krono_vits/request_action.html",
        {"form": form, "issue_request": issue_request, "action": action, "nav": "requests"},
    )


@business_access
@require_http_methods(["GET"])
def history(request):
    operations = Operation.objects.select_related(
        "pallet", "actor", "from_location", "to_location", "request"
    ).order_by("-occurred_at", "-pk")
    page = Paginator(operations, 30).get_page(request.GET.get("page"))
    return render(request, "swiss_krono_vits/history.html", {"page_obj": page, "nav": "history"})
