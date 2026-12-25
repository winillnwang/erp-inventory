from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower


class Product(models.Model):
    class Kind(models.TextChoices):
        TRADE = "trade", "商品"
        RAW = "raw", "原料"
        FINISHED = "finished", "成品"

    kind = models.CharField("品項類別", max_length=10, choices=Kind.choices, default=Kind.TRADE)
    sku = models.CharField("商品編號", max_length=40)
    name = models.CharField("商品名稱", max_length=120)
    unit = models.CharField("計量單位", max_length=16, default="件")
    minimum = models.PositiveIntegerField("安全庫存", default=0)
    standard_cost = models.DecimalField(
        "標準成本", max_digits=11, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )

    class Meta:
        ordering = ["sku"]
        constraints = [
            models.UniqueConstraint(Lower("sku"), name="product_unique_sku"),
            models.CheckConstraint(condition=models.Q(standard_cost__gte=0), name="product_standard_cost_nonnegative"),
        ]

    def __str__(self):
        return f"{self.sku} · {self.name}"


class Partner(models.Model):
    class Kind(models.TextChoices):
        SUPPLIER = "supplier", "供應商"
        CUSTOMER = "customer", "客戶"

    kind = models.CharField("類型", max_length=10, choices=Kind.choices)
    name = models.CharField("名稱", max_length=120)
    contact = models.CharField("聯絡資訊", max_length=160, blank=True)

    class Meta:
        ordering = ["kind", "name"]
        constraints = [
            models.UniqueConstraint("kind", Lower("name"), name="partner_unique_kind_name")
        ]

    def __str__(self):
        return self.name


class Warehouse(models.Model):
    name = models.CharField("倉庫名稱", max_length=100)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="warehouse_unique_name")]

    def __str__(self):
        return self.name


class Order(models.Model):
    class Kind(models.TextChoices):
        PURCHASE = "purchase", "採購單"
        SALE = "sale", "銷售單"

    class Review(models.TextChoices):
        DRAFT = "draft", "草稿"
        PENDING = "pending", "待簽核"
        RETURNED = "returned", "退回修改"
        APPROVED = "approved", "已核准"
        VOIDED = "voided", "已作廢"

    kind = models.CharField("單據類型", max_length=10, choices=Kind.choices)
    review = models.CharField("簽核狀態", max_length=10, choices=Review.choices, default=Review.DRAFT)
    version = models.PositiveIntegerField(default=1)
    partner = models.ForeignKey(Partner, models.PROTECT, verbose_name="往來對象")
    warehouse = models.ForeignKey(Warehouse, models.PROTECT, verbose_name="倉庫")
    note = models.CharField("備註", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField("建立時間", auto_now_add=True)
    closed_at = models.DateTimeField("結單時間", null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True, related_name="closed_erp_orders"
    )
    close_note = models.CharField("結單原因", max_length=300, blank=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["kind", "-id"], name="order_kind_id_idx")]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(closed_at__isnull=True, closed_by__isnull=True, close_note="")
                    | (models.Q(closed_at__isnull=False, closed_by__isnull=False) & ~models.Q(close_note=""))
                ),
                name="order_closure_audit",
            ),
        ]
        permissions = [
            ("create_purchase_order", "Can create purchase orders"),
            ("create_sale_order", "Can create sales orders"),
            ("post_order", "Can post receipts, shipments and returns"),
            ("review_order", "Can approve or return purchase and sale orders"),
        ]

    @property
    def number(self):
        prefix = "PO" if self.kind == self.Kind.PURCHASE else "SO"
        return f"{prefix}-{self.pk:06}"

    def __str__(self):
        return self.number


class OrderEvent(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "建立草稿"
        EDITED = "edited", "修改草稿"
        SUBMIT = "submit", "送簽"
        APPROVE = "approve", "核准"
        RETURN = "return", "退回"
        VOID = "void", "作廢"

    order = models.ForeignKey(Order, models.PROTECT, related_name="events")
    action = models.CharField(max_length=10, choices=Action.choices)
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["order", "version"], name="order_unique_event_version")
        ]


class OrderLine(models.Model):
    order = models.ForeignKey(Order, models.PROTECT, related_name="lines")
    product = models.ForeignKey(Product, models.PROTECT, verbose_name="商品")
    quantity = models.PositiveIntegerField("數量", validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(
        "單價", max_digits=11, decimal_places=2, validators=[MinValueValidator(0)]
    )
    fulfilled = models.PositiveIntegerField("已過帳", default=0)
    returned = models.PositiveIntegerField("已退貨", default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="order_unique_product"),
            models.CheckConstraint(
                condition=models.Q(
                    quantity__gt=0,
                    unit_price__gte=0,
                    fulfilled__lte=models.F("quantity"),
                    returned__lte=models.F("fulfilled"),
                ),
                name="order_line_quantities_valid",
            ),
        ]

    @property
    def remaining(self):
        return self.quantity - self.fulfilled

    @property
    def returnable(self):
        return self.fulfilled - self.returned

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


class StockBalance(models.Model):
    product = models.ForeignKey(Product, models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, models.PROTECT)
    quantity = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "warehouse"], name="one_balance_per_warehouse"),
        ]


class Transfer(models.Model):
    product = models.ForeignKey(Product, models.PROTECT, verbose_name="商品")
    source = models.ForeignKey(Warehouse, models.PROTECT, related_name="outgoing_transfers", verbose_name="來源倉")
    destination = models.ForeignKey(Warehouse, models.PROTECT, related_name="incoming_transfers", verbose_name="目的倉")
    quantity = models.PositiveIntegerField("調撥數量", validators=[MinValueValidator(1)])
    note = models.CharField("調撥原因", max_length=300)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField("過帳時間", auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0) & ~models.Q(source=models.F("destination")),
                name="transfer_positive_distinct_warehouses",
            )
        ]

    @property
    def number(self):
        return f"TR-{self.pk:06}"


class Movement(models.Model):
    class Kind(models.TextChoices):
        RECEIPT = "receipt", "採購收貨"
        SHIPMENT = "shipment", "銷售出貨"
        PURCHASE_RETURN = "purchase_return", "採購退貨"
        SALES_RETURN = "sales_return", "銷售退貨"
        OPENING = "opening", "期初庫存"
        ADJUSTMENT = "adjustment", "盤點調整"
        TRANSFER_OUT = "transfer_out", "調撥出庫"
        TRANSFER_IN = "transfer_in", "調撥入庫"
        MATERIAL_ISSUE = "material_issue", "製造領料"
        PRODUCTION_RECEIPT = "production_receipt", "完工入庫"

    balance = models.ForeignKey(StockBalance, models.PROTECT, related_name="movements")
    line = models.ForeignKey(OrderLine, models.PROTECT, null=True, blank=True, related_name="movements")
    transfer = models.ForeignKey(Transfer, models.PROTECT, null=True, blank=True, related_name="movements")
    batch = models.ForeignKey(
        "manufacturing.ProductionBatch", models.PROTECT, null=True, blank=True, related_name="movements"
    )
    kind = models.CharField("異動類型", max_length=20, choices=Kind.choices)
    unit_cost = models.DecimalField("過帳單位成本", max_digits=11, decimal_places=2, default=0)
    delta = models.BigIntegerField("異動數量")
    resulting_quantity = models.PositiveBigIntegerField("異動後庫存")
    note = models.CharField("原因或備註", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField("過帳時間", auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        permissions = [("adjust_stock", "Can post opening stock and stock adjustments")]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(kind__in=["receipt", "sales_return"], line__isnull=False, transfer__isnull=True, batch__isnull=True, delta__gt=0)
                    | models.Q(kind__in=["shipment", "purchase_return"], line__isnull=False, transfer__isnull=True, batch__isnull=True, delta__lt=0)
                    | models.Q(kind="opening", line__isnull=True, transfer__isnull=True, batch__isnull=True, delta__gt=0)
                    | (models.Q(kind="adjustment", line__isnull=True, transfer__isnull=True, batch__isnull=True) & ~models.Q(delta=0))
                    | models.Q(kind="transfer_out", line__isnull=True, transfer__isnull=False, batch__isnull=True, delta__lt=0)
                    | models.Q(kind="transfer_in", line__isnull=True, transfer__isnull=False, batch__isnull=True, delta__gt=0)
                    | models.Q(kind="material_issue", line__isnull=True, transfer__isnull=True, batch__isnull=False, delta__lt=0)
                    | models.Q(kind="production_receipt", line__isnull=True, transfer__isnull=True, batch__isnull=False, delta__gt=0)
                ),
                name="movement_source_and_direction",
            ),
            models.UniqueConstraint(
                fields=["transfer", "kind"], condition=models.Q(transfer__isnull=False),
                name="transfer_single_movement_per_direction",
            ),
        ]
