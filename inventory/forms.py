from django import forms
from django.forms import formset_factory

from .models import Movement, Order, OrderLine, Partner, Product, Transfer, Warehouse
from .services import available_to_post


class ProductForm(forms.ModelForm):
    immutable_fields = ("sku", "unit", "standard_cost", "kind")

    class Meta:
        model = Product
        fields = ("sku", "name", "kind", "unit", "minimum", "standard_cost")


class PartnerForm(forms.ModelForm):
    immutable_fields = ("kind",)

    class Meta:
        model = Partner
        fields = ("kind", "name", "contact")


class WarehouseForm(forms.ModelForm):
    class Meta:
        model = Warehouse
        fields = ("name",)


class OrderForm(forms.ModelForm):
    def __init__(self, *args, kind, **kwargs):
        super().__init__(*args, **kwargs)
        partner_kind = Partner.Kind.SUPPLIER if kind == Order.Kind.PURCHASE else Partner.Kind.CUSTOMER
        self.fields["partner"].queryset = Partner.objects.filter(kind=partner_kind)
        self.fields["partner"].label = Partner.Kind(partner_kind).label

    class Meta:
        model = Order
        fields = ("partner", "warehouse", "note")


class OrderLineForm(forms.ModelForm):
    class Meta:
        model = OrderLine
        fields = ("product", "quantity", "unit_price")


OrderLines = formset_factory(OrderLineForm, extra=0, min_num=1, max_num=50, absolute_max=100, validate_min=True, validate_max=True, can_delete=True)


class OrderDraftForm(OrderForm):
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)


class OrderReviewForm(forms.Form):
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)
    note = forms.CharField(label="簽核備註", max_length=300, required=False, widget=forms.Textarea(attrs={"rows": 3}))


class PostingForm(forms.Form):
    note = forms.CharField(label="備註", max_length=300, required=False)

    def __init__(self, *args, lines, mode, **kwargs):
        super().__init__(*args, **kwargs)
        self.line_ids = {}
        for line in lines:
            available = available_to_post(line, mode)
            if available:
                key = f"line_{line.pk}"
                self.fields[key] = forms.IntegerField(
                    label=f"{line.product}（可過帳 {available} {line.product.unit}）",
                    min_value=0, max_value=available, required=False,
                )
                self.line_ids[key] = line.pk
        self.order_fields([*self.line_ids, "note"])

    def quantities(self):
        return {
            line_id: self.cleaned_data[key]
            for key, line_id in self.line_ids.items()
            if self.cleaned_data[key]
        }


class OrderCloseForm(forms.Form):
    note = forms.CharField(label="結單原因", max_length=300, widget=forms.Textarea(attrs={"rows": 3}))


class TransferForm(forms.ModelForm):
    class Meta:
        model = Transfer
        fields = ("product", "source", "destination", "quantity", "note")


class StockEntryForm(forms.Form):
    kind = forms.ChoiceField(label="作業類型", choices=[
        (Movement.Kind.OPENING, Movement.Kind.OPENING.label),
        (Movement.Kind.ADJUSTMENT, Movement.Kind.ADJUSTMENT.label),
    ])
    expected = forms.IntegerField(widget=forms.HiddenInput, min_value=0, max_value=9_223_372_036_854_775_807)
    counted = forms.IntegerField(label="實際庫存數量", min_value=0, max_value=9_223_372_036_854_775_807)
    note = forms.CharField(label="異動原因", max_length=300, widget=forms.Textarea(attrs={"rows": 3}))
