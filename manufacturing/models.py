from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from inventory.models import Product, Warehouse


class BOM(models.Model):
    product = models.ForeignKey(Product, models.PROTECT, verbose_name="成品")
    version = models.CharField("版本", max_length=30)
    note = models.CharField("備註", max_length=300, blank=True)
    active = models.BooleanField("啟用", default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product__sku", "-id"]
        constraints = [models.UniqueConstraint(fields=["product", "version"], name="bom_product_version_unique")]

    def __str__(self):
        return f"{self.product} · {self.version}"


class BOMLine(models.Model):
    bom = models.ForeignKey(BOM, models.PROTECT, related_name="lines")
    material = models.ForeignKey(Product, models.PROTECT, verbose_name="原料")
    per_unit = models.PositiveIntegerField("每件用量", validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["material__sku"]
        constraints = [
            models.UniqueConstraint(fields=["bom", "material"], name="bom_material_unique"),
            models.CheckConstraint(condition=Q(per_unit__gt=0), name="bom_per_unit_positive"),
        ]


class WorkOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "草稿"
        RELEASED = "released", "已發放"
        COMPLETED = "completed", "已完工"
        CANCELLED = "cancelled", "已結束"

    bom = models.ForeignKey(BOM, models.PROTECT, verbose_name="物料清單")
    warehouse = models.ForeignKey(Warehouse, models.PROTECT, verbose_name="生產倉")
    planned = models.PositiveIntegerField("計畫生產量", validators=[MinValueValidator(1)])
    produced = models.PositiveIntegerField("累計完工量", default=0)
    due_on = models.DateField("預計完工日")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField("備註", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(condition=Q(planned__gt=0, produced__lte=models.F("planned")),
                                   name="workorder_quantities_valid"),
        ]
        permissions = [
            ("release_workorder", "Can release or end work orders"),
            ("post_production", "Can post production batches"),
        ]

    @property
    def number(self):
        return f"MO-{self.pk:06}"

    @property
    def remaining(self):
        return self.planned - self.produced

    def __str__(self):
        return self.number


class WorkMaterial(models.Model):
    order = models.ForeignKey(WorkOrder, models.PROTECT, related_name="materials")
    material = models.ForeignKey(Product, models.PROTECT)
    per_unit = models.PositiveIntegerField()

    class Meta:
        ordering = ["material__sku"]
        constraints = [
            models.UniqueConstraint(fields=["order", "material"], name="work_material_unique"),
            models.CheckConstraint(condition=Q(per_unit__gt=0), name="work_material_per_unit_positive"),
        ]


class ProductionBatch(models.Model):
    order = models.ForeignKey(WorkOrder, models.PROTECT, related_name="batches")
    quantity = models.PositiveIntegerField("完工數量", validators=[MinValueValidator(1)])
    note = models.CharField("批次備註", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="production_quantity_positive")]

    @property
    def number(self):
        return f"MF-{self.pk:06}"


class WorkEvent(models.Model):
    order = models.ForeignKey(WorkOrder, models.PROTECT, related_name="events")
    status = models.CharField("結果", max_length=10, choices=WorkOrder.Status.choices)
    note = models.CharField("原因", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
