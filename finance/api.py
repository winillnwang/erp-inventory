from decimal import Decimal

from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from inventory.api import InventoryViewSet, perform_operation, require_permission
from inventory.models import Order

from . import services
from .models import Account, CreditApplication, Invoice, Journal, JournalLine, Payment


class FinancePermission(BasePermission):
    def has_permission(self, request, view):
        return request.user.has_perm("finance.view_account")


class InvoiceReadSerializer(serializers.ModelSerializer):
    number = serializers.CharField(read_only=True)
    outstanding = serializers.DecimalField(max_digits=24, decimal_places=2, read_only=True)

    class Meta:
        model = Invoice
        fields = (
            "id", "number", "order", "partner", "kind", "issued_on", "due_on",
            "total", "settled", "outstanding", "note",
        )


class InvoiceIssueSerializer(serializers.Serializer):
    order = serializers.PrimaryKeyRelatedField(queryset=Order.objects.all())
    kind = serializers.ChoiceField(choices=Invoice.Kind.choices)
    issued_on = serializers.DateField()
    due_on = serializers.DateField()
    note = serializers.CharField(max_length=300, allow_blank=True, default="")


class PaymentSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(max_digits=24, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = Payment
        fields = ("id", "amount", "paid_on", "reference")


class CreditSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(max_digits=24, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = CreditApplication
        fields = ("id", "target", "amount", "applied_on")


class JournalLineSerializer(serializers.ModelSerializer):
    account = serializers.SlugRelatedField(read_only=True, slug_field="code")

    class Meta:
        model = JournalLine
        fields = ("account", "debit", "credit")


class JournalReadSerializer(serializers.ModelSerializer):
    number = serializers.CharField(read_only=True)
    lines = JournalLineSerializer(many=True, read_only=True)

    class Meta:
        model = Journal
        fields = ("id", "number", "booked_on", "memo", "source", "source_id", "reversal_of", "lines")


class JournalItemSerializer(serializers.Serializer):
    account = serializers.SlugRelatedField(queryset=Account.objects.all(), slug_field="code")
    side = serializers.ChoiceField(choices=("debit", "credit"))
    amount = serializers.DecimalField(max_digits=24, decimal_places=2, min_value=Decimal("0.01"))


class JournalPostSerializer(serializers.Serializer):
    booked_on = serializers.DateField()
    memo = serializers.CharField(max_length=300)
    lines = JournalItemSerializer(many=True, min_length=2, max_length=50)


class JournalReverseSerializer(serializers.Serializer):
    memo = serializers.CharField(max_length=300)


class InvoiceViewSet(mixins.CreateModelMixin, InventoryViewSet):
    permission_classes = [FinancePermission]
    queryset = Invoice.objects.select_related("order")
    serializer_class = InvoiceReadSerializer

    @extend_schema(request=InvoiceIssueSerializer, responses={201: InvoiceReadSerializer})
    def create(self, request, *args, **kwargs):
        require_permission(request.user, "finance.add_invoice")
        serializer = InvoiceIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invoice = perform_operation(services.issue_invoice, user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(invoice).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=PaymentSerializer, responses={201: PaymentSerializer})
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        require_permission(request.user, "finance.add_payment")
        serializer = PaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = perform_operation(
            services.record_payment, invoice=self.get_object(), user=request.user, **serializer.validated_data
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=CreditSerializer, responses={201: CreditSerializer})
    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        require_permission(request.user, "finance.add_creditapplication")
        serializer = CreditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        credit = perform_operation(
            services.apply_credit, credit=self.get_object(), user=request.user, **serializer.validated_data
        )
        return Response(CreditSerializer(credit).data, status=status.HTTP_201_CREATED)


class JournalViewSet(mixins.CreateModelMixin, InventoryViewSet):
    permission_classes = [FinancePermission]
    queryset = Journal.objects.prefetch_related("lines__account")
    serializer_class = JournalReadSerializer

    @extend_schema(request=JournalPostSerializer, responses={201: JournalReadSerializer})
    def create(self, request, *args, **kwargs):
        require_permission(request.user, "finance.post_manual_journal")
        serializer = JournalPostSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        entries = [
            (line["account"].code, line["amount"] if line["side"] == "debit" else -line["amount"])
            for line in data["lines"]
        ]
        journal = perform_operation(
            services.manual_journal, user=request.user, entries=entries, booked_on=data["booked_on"], memo=data["memo"],
        )
        return Response(self.get_serializer(journal).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=JournalReverseSerializer, responses={201: JournalReadSerializer})
    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        require_permission(request.user, "finance.post_manual_journal")
        serializer = JournalReverseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        journal = perform_operation(
            services.reverse_manual, journal=self.get_object(), user=request.user, **serializer.validated_data
        )
        return Response(self.get_serializer(journal).data, status=status.HTTP_201_CREATED)
