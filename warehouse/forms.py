"""Ukrainian forms. All writes are delegated to the transactional service layer."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import UNKNOWN_UNIT, Location, Pallet


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Ім’я користувача",
        widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    password = forms.CharField(
        label="Пароль",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    error_messages = {
        "invalid_login": "Неправильне ім’я користувача або пароль.",
        "inactive": "Цей обліковий запис вимкнено.",
    }


class PalletForm(forms.ModelForm):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = Pallet
        fields = [
            "number",
            "decor",
            "position",
            "sheet_count",
            "grammage",
            "grammage_unit",
            "line_speed",
            "line_speed_unit",
            "production_operator",
            "saturation",
            "saturation_unit",
            "moisture",
            "moisture_unit",
            "resin",
            "resin_unit",
            "bstage",
            "bstage_unit",
        ]
        labels = {
            "number": "Номер палети",
            "decor": "Папір / код декору",
            "position": "Виробниче позначення",
            "sheet_count": "Кількість аркушів",
            "grammage": "Граматура",
            "grammage_unit": "Одиниця граматури",
            "line_speed": "Швидкість виробничої лінії",
            "line_speed_unit": "Одиниця швидкості",
            "production_operator": "ПІБ оператора виробничої лінії",
            "saturation": "Насичення",
            "saturation_unit": "Одиниця насичення",
            "moisture": "Вологість",
            "moisture_unit": "Одиниця вологості",
            "resin": "Вміст смол",
            "resin_unit": "Одиниця вмісту смол",
            "bstage": "Бістейдж",
            "bstage_unit": "Одиниця бістейджу",
        }
        widgets = {
            "number": forms.TextInput(attrs={"autofocus": True, "placeholder": "Наприклад, 4420"}),
            "decor": forms.TextInput(attrs={"placeholder": "Вид паперу або код декору"}),
            "sheet_count": forms.NumberInput(attrs={"min": 1, "step": 1}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name.endswith("_unit"):
                field.required = False
        if self.instance.pk:
            self.fields["expected_revision"].required = True
            self.fields["expected_revision"].initial = self.instance.revision

    def clean(self):
        data = super().clean()
        for name in self.fields:
            if name.endswith("_unit") and not data.get(name):
                data[name] = UNKNOWN_UNIT
        return data

    @property
    def identity_fields(self):
        return [self[name] for name in ("number", "decor", "position", "sheet_count")]

    @property
    def production_fields(self):
        return [
            self[name]
            for name in (
                "grammage",
                "grammage_unit",
                "line_speed",
                "line_speed_unit",
                "production_operator",
            )
        ]

    @property
    def analysis_fields(self):
        return [
            self[name]
            for name in (
                "saturation",
                "saturation_unit",
                "moisture",
                "moisture_unit",
                "resin",
                "resin_unit",
                "bstage",
                "bstage_unit",
            )
        ]


class RevisionForm(forms.Form):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput)


class NoteForm(forms.Form):
    note = forms.CharField(
        label="Примітка",
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class MoveForm(NoteForm):
    location = forms.ModelChoiceField(
        label="Нове місце",
        queryset=Location.objects.none(),
        empty_label="Оберіть місце на складі",
    )

    def __init__(self, *args, pallet=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = Location.objects.filter(
            kind__in=(Location.Kind.TEMP, Location.Kind.SLOT)
        ).exclude(pk=pallet.location_id if pallet else None)
        self.order_fields(("location", "note"))


class IssueForm(NoteForm):
    line = forms.ModelChoiceField(
        label="Цільова лінія ламінату",
        queryset=Location.objects.none(),
        empty_label="Оберіть лінію",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["line"].queryset = Location.objects.filter(
            kind=Location.Kind.LINE, code__in=("3", "4", "8")
        )
        self.fields["note"].required = True
        self.fields["note"].label = "Підстава видачі за паперовим замовленням"
        self.fields["note"].help_text = "Укажіть номер замовлення або іншу зрозумілу підставу."
        self.order_fields(("line", "note"))


class RequestForm(forms.Form):
    line = forms.ModelChoiceField(
        label="Цільова лінія ламінату",
        queryset=Location.objects.none(),
        empty_label="Оберіть лінію",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["line"].queryset = Location.objects.filter(
            kind=Location.Kind.LINE, code__in=("3", "4", "8")
        )
