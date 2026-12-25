from django import forms
from django.forms import formset_factory
from django.utils import timezone

from inventory.models import Product

from .models import BOM, BOMLine, WorkOrder


class BOMForm(forms.ModelForm):
    class Meta:
        model = BOM
        fields = ("product", "version", "note")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(kind=Product.Kind.FINISHED)


class BOMLineForm(forms.ModelForm):
    class Meta:
        model = BOMLine
        fields = ("material", "per_unit")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["material"].queryset = Product.objects.exclude(kind=Product.Kind.TRADE)


BOMLines = formset_factory(
    BOMLineForm, extra=0, min_num=1, max_num=50, absolute_max=100,
    validate_min=True, validate_max=True, can_delete=True,
)


class WorkOrderForm(forms.ModelForm):
    class Meta:
        model = WorkOrder
        fields = ("bom", "warehouse", "planned", "due_on", "note")
        widgets = {"due_on": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bom"].queryset = BOM.objects.filter(active=True).select_related("product")
        self.fields["due_on"].initial = timezone.localdate


class WorkActionForm(forms.Form):
    note = forms.CharField(label="原因或備註", max_length=300, widget=forms.Textarea(attrs={"rows": 3}), required=False)


class BatchForm(forms.Form):
    quantity = forms.IntegerField(label="完工數量", min_value=1, max_value=2_147_483_647)
    note = forms.CharField(label="批次備註", max_length=300, required=False)
