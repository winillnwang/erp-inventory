from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from inventory.models import Order, OrderLine, Partner


class Account(models.Model):
    class Kind(models.TextChoices):
        ASSET = "asset", "資產"
        LIABILITY = "liability", "負債"
        EQUITY = "equity", "權益"
        REVENUE = "revenue", "收入"
        EXPENSE = "expense", "費用"

    code = models.CharField("科目代碼", max_length=10, unique=True)
    name = models.CharField("科目名稱", max_length=80)
    kind = models.CharField("科目類別", max_length=10, choices=Kind.choices)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} · {self.name}"


class Journal(models.Model):
    booked_on = models.DateField("入帳日期", db_index=True)
    memo = models.CharField("摘要", max_length=300)
    source = models.CharField("來源", max_length=30)
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    reversal_of = models.OneToOneField("self", models.PROTECT, null=True, blank=True, related_name="reversal")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-booked_on", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "source_id"], condition=Q(source_id__isnull=False), name="journal_unique_source",
            ),
        ]
        permissions = [("post_manual_journal", "Can post and reverse manual journals")]

    @property
    def number(self):
        return f"GL-{self.pk:06}"

    def __str__(self):
        return self.number


class JournalLine(models.Model):
    journal = models.ForeignKey(Journal, models.PROTECT, related_name="lines")
    account = models.ForeignKey(Account, models.PROTECT)
    debit = models.DecimalField("借方", max_digits=24, decimal_places=2, default=0)
    credit = models.DecimalField("貸方", max_digits=24, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(debit__gt=0, credit=0) | Q(debit=0, credit__gt=0),
                name="journal_line_one_side",
            ),
        ]


class Invoice(models.Model):
    class Kind(models.TextChoices):
        CHARGE = "charge", "請款"
        CREDIT = "credit", "折讓"

    order = models.ForeignKey(Order, models.PROTECT, related_name="invoices")
    partner = models.ForeignKey(Partner, models.PROTECT)
    kind = models.CharField("類型", max_length=8, choices=Kind.choices)
    issued_on = models.DateField("入帳日期")
    due_on = models.DateField("到期日期")
    total = models.DecimalField("總額", max_digits=24, decimal_places=2)
    settled = models.DecimalField("已沖銷", max_digits=24, decimal_places=2, default=0)
    note = models.CharField("備註", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_on", "-id"]
        indexes = [models.Index(fields=["partner", "due_on"], name="invoice_partner_due_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(total__gt=0, settled__gte=0, settled__lte=models.F("total"),
                            due_on__gte=models.F("issued_on")),
                name="invoice_balance_valid",
            ),
        ]

    @property
    def number(self):
        prefix = "AR" if self.order.kind == Order.Kind.SALE else "AP"
        suffix = "C" if self.kind == self.Kind.CREDIT else ""
        return f"{prefix}{suffix}-{self.pk:06}"

    @property
    def outstanding(self):
        return self.total - self.settled


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, models.PROTECT, related_name="lines")
    order_line = models.ForeignKey(OrderLine, models.PROTECT, related_name="invoice_lines")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=11, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["invoice", "order_line"], name="invoice_unique_order_line"),
            models.CheckConstraint(condition=Q(quantity__gt=0, unit_price__gt=0), name="invoice_line_positive"),
        ]

    @property
    def amount(self):
        return self.quantity * self.unit_price


class Payment(models.Model):
    invoice = models.ForeignKey(Invoice, models.PROTECT, related_name="payments")
    amount = models.DecimalField("金額", max_digits=24, decimal_places=2)
    paid_on = models.DateField("收付款日期")
    reference = models.CharField("銀行或付款參考號", max_length=80)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_on", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
            models.UniqueConstraint(fields=["invoice", "reference"], name="payment_reference_unique_per_invoice"),
        ]

    @property
    def number(self):
        return f"PM-{self.pk:06}"


class CreditApplication(models.Model):
    credit = models.ForeignKey(Invoice, models.PROTECT, related_name="credit_applications")
    target = models.ForeignKey(Invoice, models.PROTECT, related_name="applied_credits")
    amount = models.DecimalField("沖抵金額", max_digits=24, decimal_places=2)
    applied_on = models.DateField("沖抵日期")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)

    class Meta:
        ordering = ["-applied_on", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0) & ~Q(credit=models.F("target")),
                name="credit_application_positive_distinct",
            ),
        ]
