from django.db import IntegrityError, transaction

from finance.services import post_production_journal
from inventory.models import Movement, Product
from inventory.services import InventoryError, locked_balance, record_movement

from .models import BOM, BOMLine, ProductionBatch, WorkEvent, WorkMaterial, WorkOrder


@transaction.atomic
def create_bom(*, product, version, note, lines, user):
    if product.kind != Product.Kind.FINISHED:
        raise InventoryError("物料清單只能建立在成品上。")
    materials = [line["material"].pk for line in lines]
    if not 1 <= len(materials) <= 50 or len(set(materials)) != len(materials) or product.pk in materials:
        raise InventoryError("請提供 1 至 50 筆不重複的投入品項，且不可包含成品本身。")
    if any(line["material"].kind == Product.Kind.TRADE for line in lines):
        raise InventoryError("物料清單的投入品項須為原料或子組件成品。")
    try:
        with transaction.atomic():
            bom = BOM.objects.create(product=product, version=version, note=note, created_by=user)
    except IntegrityError as error:
        raise InventoryError("此成品已使用相同的 BOM 版本。") from error
    BOMLine.objects.bulk_create([BOMLine(bom=bom, **line) for line in lines])
    return bom


@transaction.atomic
def create_work_order(*, bom, warehouse, planned, due_on, note, user):
    if not bom.active:
        raise InventoryError("此 BOM 版本已停用。")
    order = WorkOrder.objects.create(
        bom=bom, warehouse=warehouse, planned=planned, due_on=due_on, note=note, created_by=user,
    )
    WorkMaterial.objects.bulk_create([
        WorkMaterial(order=order, material_id=line.material_id, per_unit=line.per_unit)
        for line in bom.lines.all()
    ])
    WorkEvent.objects.create(order=order, status=order.status, created_by=user)
    return order


@transaction.atomic
def change_work_order(*, order, action, note, user):
    order = WorkOrder.objects.select_for_update().get(pk=order.pk)
    if action == "release" and order.status == WorkOrder.Status.DRAFT:
        order.status = WorkOrder.Status.RELEASED
    elif action == "cancel" and order.status in (WorkOrder.Status.DRAFT, WorkOrder.Status.RELEASED):
        if not note:
            raise InventoryError("結束製令時須填寫原因。")
        order.status = WorkOrder.Status.CANCELLED
    else:
        raise InventoryError("目前製令狀態不允許這項操作。")
    order.save(update_fields=["status"])
    WorkEvent.objects.create(order=order, status=order.status, note=note, created_by=user)
    return order


@transaction.atomic
def complete_batch(*, order, quantity, note, user):
    order = WorkOrder.objects.select_for_update(of=("self",)).select_related("bom__product").get(pk=order.pk)
    if order.status != WorkOrder.Status.RELEASED or not 1 <= quantity <= order.remaining:
        raise InventoryError("只能對已發放製令過帳，且數量不可超過剩餘計畫量。")
    materials = list(order.materials.select_related("material"))
    product = order.bom.product
    if product.standard_cost <= 0 or any(item.material.standard_cost <= 0 for item in materials):
        raise InventoryError("完工前須為成品與全部投入物料建立標準成本。")
    balances = {
        product_id: locked_balance(product_id, order.warehouse_id)
        for product_id in sorted([product.pk, *(item.material_id for item in materials)])
    }
    batch = ProductionBatch.objects.create(order=order, quantity=quantity, note=note, created_by=user)
    movements = [
        record_movement(
            balance=balances[item.material_id], kind=Movement.Kind.MATERIAL_ISSUE,
            delta=-item.per_unit * quantity, note=note, user=user, batch=batch,
        )
        for item in materials
    ]
    movements.append(record_movement(
        balance=balances[product.pk], kind=Movement.Kind.PRODUCTION_RECEIPT,
        delta=quantity, note=note, user=user, batch=batch,
    ))
    post_production_journal(batch, movements, user)
    order.produced += quantity
    if not order.remaining:
        order.status = WorkOrder.Status.COMPLETED
        WorkEvent.objects.create(order=order, status=order.status, note=note, created_by=user)
    order.save(update_fields=["produced", "status"])
    return batch
