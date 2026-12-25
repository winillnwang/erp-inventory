from django import forms
from django.forms import formset_factory
from django.utils import timezone

from .models import Account, Invoice
from .services import CONTROL_ACCOUNTS

DATE = forms.DateInput(attrs={"type": "date"})


class InvoiceForm(forms.Form):
    kind = forms.ChoiceField(label="類型", choices=Invoice.Kind.choices)
    issued_on = forms.DateField(label="入帳日期", widget=DATE, initial=timezone.localdate)
    due_on = forms.DateField(label="到期日期", widget=DATE, initial=timezone.localdate)
    note = forms.CharField(label="備註", max_length=300, required=False)


class PaymentForm(forms.Form):
    amount = forms.DecimalField(label="金額", min_value=0.01, max_digits=24, decimal_places=2)
    paid_on = forms.DateField(label="收付款日期", widget=DATE, initial=timezone.localdate)
    reference = forms.CharField(label="銀行或付款參考號", max_length=80)


class CreditForm(forms.Form):
    target = forms.ModelChoiceField(label="沖抵請款單", queryset=Invoice.objects.none())
    amount = forms.DecimalField(label="沖抵金額", min_value=0.01, max_digits=24, decimal_places=2)
    applied_on = forms.DateField(label="沖抵日期", widget=DATE, initial=timezone.localdate)

    def __init__(self, *args, credit, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target"].queryset = Invoice.objects.filter(
            order=credit.order, kind=Invoice.Kind.CHARGE,
        ).select_related("order")
        self.fields["target"].label_from_instance = lambda invoice: f"{invoice.number} · 餘額 {invoice.outstanding:,.2f}"


class ManualJournalForm(forms.Form):
    booked_on = forms.DateField(label="入帳日期", widget=DATE, initial=timezone.localdate)
    memo = forms.CharField(label="摘要", max_length=300)


class JournalLineForm(forms.Form):
    account = forms.ModelChoiceField(
        label="科目", queryset=Account.objects.exclude(code__in=CONTROL_ACCOUNTS)
    )
    side = forms.ChoiceField(label="借貸", choices=(("debit", "借方"), ("credit", "貸方")))
    amount = forms.DecimalField(label="金額", min_value=0.01, max_digits=24, decimal_places=2)


JournalLines = formset_factory(
    JournalLineForm, extra=0, min_num=2, max_num=50, absolute_max=100,
    validate_min=True, validate_max=True, can_delete=True,
)


class ReverseForm(forms.Form):
    memo = forms.CharField(label="沖銷原因", max_length=300)


class PeriodForm(forms.Form):
    start = forms.DateField(label="起日", widget=DATE, required=False)
    end = forms.DateField(label="迄日", widget=DATE, required=False)

    def clean(self):
        values = super().clean()
        start, end = values.get("start"), values.get("end")
        if start and end and start > end:
            raise forms.ValidationError("起日須早於或等於迄日。")
        return values


class AgingForm(forms.Form):
    as_of = forms.DateField(label="結算日", widget=DATE, required=False)
    kind = forms.ChoiceField(label="類型", choices=(("sale", "應收"), ("purchase", "應付")), required=False)
