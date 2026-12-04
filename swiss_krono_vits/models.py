from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

UNKNOWN_UNIT = "Не уточнено"


class Location(models.Model):
    class Kind(models.TextChoices):
        TEMP = "temp", "Тимчасова зона"
        SLOT = "slot", "Адресне палетомісце"
        LINE = "line", "Лінія ламінату"

    code = models.CharField("Код місця", max_length=40, unique=True)
    name = models.CharField("Назва", max_length=100)
    kind = models.CharField("Тип", max_length=10, choices=Kind.choices)

    class Meta:
        ordering = ("kind", "code")
        verbose_name = "Місце"
        verbose_name_plural = "Місця"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=["temp", "slot", "line"]), name="location_valid_kind"
            ),
            models.CheckConstraint(
                condition=~Q(kind="line") | Q(code__in=["3", "4", "8"]),
                name="location_supported_line",
            ),
            models.UniqueConstraint(
                fields=["kind"], condition=Q(kind="temp"), name="one_temporary_zone"
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.kind == self.Kind.LINE and self.code not in {"3", "4", "8"}:
            raise ValidationError({"code": "Доступні лише лінії №3, №4 та №8."})
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            used = self.pallets.exists() or self.arrivals.exists() or self.departures.exists()
            used = used or self.target_requests.exists()
            if used and previous and (previous.code != self.code or previous.kind != self.kind):
                raise ValidationError("Код і тип використаного місця змінювати не можна.")


class Pallet(models.Model):
    class State(models.TextChoices):
        DRAFT = "draft", "Чернетка"
        READY = "ready", "Готова до приймання"
        STOCK = "stock", "На складі"
        ISSUED = "issued", "Видана"

    class Position(models.TextChoices):
        TOP = "top", "Верх"
        BOTTOM = "bottom", "Низ"

    number = models.CharField("Номер палети", max_length=40, unique=True)
    decor = models.CharField("Папір або код декору", max_length=120, db_index=True)
    position = models.CharField("Виробниче позначення", max_length=10, choices=Position.choices)
    sheet_count = models.PositiveIntegerField(
        "Кількість аркушів", validators=[MinValueValidator(1)]
    )
    grammage = models.DecimalField(
        "Граматура", max_digits=14, decimal_places=4, null=True, blank=True
    )
    grammage_unit = models.CharField("Одиниця граматури", max_length=40, default=UNKNOWN_UNIT)
    line_speed = models.DecimalField(
        "Швидкість виробничої лінії", max_digits=14, decimal_places=4, null=True, blank=True
    )
    line_speed_unit = models.CharField("Одиниця швидкості", max_length=40, default=UNKNOWN_UNIT)
    production_operator = models.CharField("ПІБ оператора лінії", max_length=150, blank=True)
    saturation = models.DecimalField(
        "Насичення", max_digits=14, decimal_places=4, null=True, blank=True
    )
    saturation_unit = models.CharField("Одиниця насичення", max_length=40, default=UNKNOWN_UNIT)
    moisture = models.DecimalField(
        "Вологість", max_digits=14, decimal_places=4, null=True, blank=True
    )
    moisture_unit = models.CharField("Одиниця вологості", max_length=40, default=UNKNOWN_UNIT)
    resin = models.DecimalField(
        "Вміст смол", max_digits=14, decimal_places=4, null=True, blank=True
    )
    resin_unit = models.CharField("Одиниця вмісту смол", max_length=40, default=UNKNOWN_UNIT)
    bstage = models.DecimalField("Бістейдж", max_digits=14, decimal_places=4, null=True, blank=True)
    bstage_unit = models.CharField("Одиниця бістейдж", max_length=40, default=UNKNOWN_UNIT)
    state = models.CharField("Стан", max_length=10, choices=State.choices, default=State.DRAFT)
    revision = models.PositiveIntegerField(default=1, editable=False)
    lab_revision = models.PositiveIntegerField(null=True, blank=True, editable=False)
    label_revision = models.PositiveIntegerField(null=True, blank=True, editable=False)
    lab_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="confirmed_analyses",
        editable=False,
    )
    lab_confirmed_at = models.DateTimeField(null=True, blank=True, editable=False)
    label_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="confirmed_labels",
        editable=False,
    )
    label_confirmed_at = models.DateTimeField(null=True, blank=True, editable=False)
    accepted_at = models.DateTimeField(null=True, blank=True, editable=False)
    location = models.ForeignKey(
        Location, on_delete=models.PROTECT, null=True, blank=True, related_name="pallets"
    )
    # This separate unique key enforces slot capacity in PostgreSQL, while TEMP/LINE are unbounded.
    slot = models.OneToOneField(
        Location,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="occupant",
        editable=False,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_pallets"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_demo = models.BooleanField("Навчальні дані", default=False)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "Палета"
        verbose_name_plural = "Палети"
        indexes = [models.Index(fields=["state", "position"], name="skv_pallet_state_position_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(sheet_count__gt=0), name="pallet_positive_sheets"),
            models.CheckConstraint(
                condition=Q(position__in=["top", "bottom"]), name="pallet_valid_position"
            ),
            models.CheckConstraint(
                condition=Q(state__in=["draft", "ready", "stock", "issued"]),
                name="pallet_valid_state",
            ),
            models.CheckConstraint(
                condition=(
                    Q(state__in=["draft", "ready"], accepted_at__isnull=True, location__isnull=True)
                    | Q(
                        state__in=["stock", "issued"],
                        accepted_at__isnull=False,
                        location__isnull=False,
                    )
                ),
                name="pallet_state_location_consistent",
            ),
            models.CheckConstraint(
                condition=Q(slot__isnull=True) | Q(slot=F("location"), state="stock"),
                name="pallet_slot_matches_location",
            ),
        ]

    def __str__(self):
        return f"№{self.number} – {self.decor}"

    @property
    def lab_values(self):
        return [
            ("Насичення", self.saturation, self.saturation_unit),
            ("Вологість", self.moisture, self.moisture_unit),
            ("Вміст смол", self.resin, self.resin_unit),
            ("Бістейдж", self.bstage, self.bstage_unit),
        ]

    def clean(self):
        super().clean()
        if self.location_id:
            if self.state == self.State.STOCK:
                if self.location.kind not in {Location.Kind.TEMP, Location.Kind.SLOT}:
                    raise ValidationError("Палета на складі повинна бути в зоні або палетомісці.")
                expected_slot = (
                    self.location_id if self.location.kind == Location.Kind.SLOT else None
                )
                if self.slot_id != expected_slot:
                    raise ValidationError("Зайнятість палетомісця не відповідає поточному місцю.")
            elif self.state == self.State.ISSUED and self.location.kind != Location.Kind.LINE:
                raise ValidationError("Видана палета повинна перебувати на лінії ламінату.")


class IssueRequest(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Нова"
        FULFILLED = "fulfilled", "Виконана"
        CANCELLED = "cancelled", "Скасована"

    pallet = models.ForeignKey(Pallet, on_delete=models.PROTECT, related_name="requests")
    target_line = models.ForeignKey(
        Location, on_delete=models.PROTECT, related_name="target_requests"
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_requests"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="closed_requests",
        null=True,
        blank=True,
    )
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "Заявка"
        verbose_name_plural = "Заявки"
        constraints = [
            models.UniqueConstraint(
                fields=["pallet"], condition=Q(status="new"), name="one_open_request_per_pallet"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["new", "fulfilled", "cancelled"]),
                name="request_valid_status",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="new", closed_at__isnull=True, closed_by__isnull=True)
                    | Q(
                        status__in=["fulfilled", "cancelled"],
                        closed_at__isnull=False,
                        closed_by__isnull=False,
                    )
                ),
                name="request_closure_consistent",
            ),
        ]

    def __str__(self):
        return f"Заявка №{self.pk} – палета {self.pallet.number}"

    def clean(self):
        super().clean()
        if self.target_line_id and self.target_line.kind != Location.Kind.LINE:
            raise ValidationError({"target_line": "Оберіть лінію ламінату №3, №4 або №8."})


class Operation(models.Model):
    class Kind(models.TextChoices):
        RECEIVE = "receive", "Приймання"
        PLACE = "place", "Розміщення"
        MOVE = "move", "Переміщення"
        FLIP = "flip", "Переворот"
        ISSUE = "issue", "Видача"

    pallet = models.ForeignKey(Pallet, on_delete=models.PROTECT, related_name="operations")
    kind = models.CharField("Тип операції", max_length=10, choices=Kind.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="swiss_krono_vits_operations",
    )
    occurred_at = models.DateTimeField(auto_now_add=True)
    from_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, null=True, blank=True, related_name="departures"
    )
    to_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, null=True, blank=True, related_name="arrivals"
    )
    note = models.TextField("Примітка", blank=True)
    request = models.OneToOneField(
        IssueRequest, on_delete=models.PROTECT, null=True, blank=True, related_name="operation"
    )

    class Meta:
        ordering = ("-occurred_at", "-pk")
        verbose_name = "Операція"
        verbose_name_plural = "Операції"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=["receive", "place", "move", "flip", "issue"]),
                name="operation_valid_kind",
            )
        ]

    def __str__(self):
        return f"{self.get_kind_display()} – {self.pallet.number}"
