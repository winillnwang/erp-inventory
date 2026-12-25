from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Movement, Order, OrderEvent, OrderLine, Partner, StockBalance, Transfer


class InventoryError(Exception):
    pass


def create_permission(kind):
    return f"inventory.create_{kind}_order"


def available_to_post(line, mode):
    return line.remaining if mode == "fulfill" else line.returnable


def validate_draft(kind, partner, lines):
    partner_kind = {
        Order.Kind.PURCHASE: Partner.Kind.SUPPLIER,
        Order.Kind.SALE: Partner.Kind.CUSTOMER,
    }.get(kind)
    if not partner_kind or partner.kind != partner_kind:
        raise InventoryError("採購單須選供應商，銷售單須選客戶。")
    if not 1 <= len(lines) <= 50:
        raise InventoryError("單據須有 1 到 50 筆商品。")
    if len({line["product"].pk for line in lines}) != len(lines):
        raise InventoryError("同一商品請合併為一筆明細。")


def record_order_event(order, action, user, note=""):
    OrderEvent.objects.create(
        order=order, action=action, version=order.version, note=note, created_by=user,
        snapshot={
            "review": order.review, "partner": order.partner_id, "warehouse": order.warehouse_id,
            "note": order.note, "lines": [
                {"sku": item.product.sku, "qty": item.quantity, "unit_price": str(item.unit_price)}
                for item in order.lines.select_related("product")
            ],
        },
    )


@transaction.atomic
def create_order(*, kind, partner, warehouse, note, lines, user):
    validate_draft(kind, partner, lines)
    order = Order.objects.create(
        kind=kind, partner=partner, warehouse=warehouse, note=note, created_by=user
    )
    OrderLine.objects.bulk_create([OrderLine(order=order, **line) for line in lines])
    record_order_event(order, OrderEvent.Action.CREATED, user)
    return order


EDITABLE_REVIEWS = (Order.Review.DRAFT, Order.Review.RETURNED)
REVIEW_TRANSITIONS = {
    "submit": (EDITABLE_REVIEWS, Order.Review.PENDING),
    "approve": ((Order.Review.PENDING,), Order.Review.APPROVED),
    "return": ((Order.Review.PENDING,), Order.Review.RETURNED),
    "void": ((*EDITABLE_REVIEWS, Order.Review.PENDING), Order.Review.VOIDED),
}


def can_own_draft(order, user):
    return user.has_perm(create_permission(order.kind)) and (user.is_superuser or order.created_by_id == user.pk)


def can_review_order(order, user):
    return (
        user.has_perm("inventory.review_order")
        and order.created_by_id != user.pk
        and not order.events.filter(
            version=order.version, action=OrderEvent.Action.SUBMIT, created_by=user,
        ).exists()
    )


@transaction.atomic
def edit_order(*, order, version, partner, warehouse, note, lines, user):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if not can_own_draft(order, user):
        raise PermissionDenied
    if order.version != version or order.review not in EDITABLE_REVIEWS:
        raise InventoryError("單據版本或狀態已變動，請重新開啟。")
    validate_draft(order.kind, partner, lines)
    order.lines.all().delete()
    OrderLine.objects.bulk_create([OrderLine(order=order, **line) for line in lines])
    order.partner = partner
    order.warehouse = warehouse
    order.note = note
    order.version += 1
    order.save(update_fields=["partner", "warehouse", "note", "version"])
    record_order_event(order, OrderEvent.Action.EDITED, user)
    return order


@transaction.atomic
def review_order(*, order, action, version, note, user):
    order = Order.objects.select_for_update().get(pk=order.pk)
    reviewer_action = action in ("approve", "return")
    allowed = can_review_order(order, user) if reviewer_action else can_own_draft(order, user)
    if not allowed:
        raise PermissionDenied
    transition = REVIEW_TRANSITIONS.get(action)
    if not transition or order.review not in transition[0] or order.version != version:
        raise InventoryError("單據版本或狀態已變動，請重新開啟。")
    if action in ("return", "void") and not note:
        raise InventoryError("退回或作廢須填寫原因。")
    order.review = transition[1]
    order.version += 1
    order.save(update_fields=["review", "version"])
    record_order_event(order, action, user, note)
    return order


def locked_balance(product_id, warehouse_id):
    balance, _ = StockBalance.objects.select_for_update().get_or_create(
        product_id=product_id, warehouse_id=warehouse_id
    )
    return balance


def record_movement(*, balance, kind, delta, note, user, line=None, transfer=None, batch=None):
    resulting_quantity = balance.quantity + delta
    if resulting_quantity < 0:
        raise InventoryError(f"庫存不足。目前有 {balance.quantity}，本次需扣除 {-delta}。")
    if resulting_quantity > 9_223_372_036_854_775_807:
        raise InventoryError("庫存超出系統可記錄的數量。")
    balance.quantity = resulting_quantity
    balance.save(update_fields=["quantity"])
    movement = Movement.objects.create(
        balance=balance, line=line, transfer=transfer, batch=batch, kind=kind, delta=delta,
        unit_cost=balance.product.standard_cost, resulting_quantity=resulting_quantity, note=note, created_by=user,
    )
    if batch is None:
        from finance.services import post_stock_movement

        post_stock_movement(movement)
    return movement


POSTING_KINDS = {
    (Order.Kind.PURCHASE, "fulfill"): (Movement.Kind.RECEIPT, 1),
    (Order.Kind.SALE, "fulfill"): (Movement.Kind.SHIPMENT, -1),
    (Order.Kind.PURCHASE, "return"): (Movement.Kind.PURCHASE_RETURN, -1),
    (Order.Kind.SALE, "return"): (Movement.Kind.SALES_RETURN, 1),
}


@transaction.atomic
def post_order(*, order, mode, quantities, note, user):
    if not quantities:
        raise InventoryError("請輸入至少一筆過帳數量。")
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.review != Order.Review.APPROVED:
        raise InventoryError("單據核准後才可收出貨或退貨。")
    if order.closed_at and mode == "fulfill":
        raise InventoryError("此單據已結單，可依原過帳數量辦理退貨。")
    kind, direction = POSTING_KINDS[order.kind, mode]
    lines = list(order.lines.filter(pk__in=quantities).select_related("product").order_by("product_id"))
    if len(lines) != len(quantities):
        raise InventoryError("過帳明細不屬於此單據。")
    results = []
    for line in lines:
        quantity = quantities[line.pk]
        available = available_to_post(line, mode)
        if not 1 <= quantity <= available:
            raise InventoryError(f"{line.product.name}最多可過帳 {available} {line.product.unit}。")
        balance = locked_balance(line.product_id, order.warehouse_id)
        results.append(record_movement(
            balance=balance, line=line, kind=kind, delta=quantity * direction,
            note=note, user=user,
        ))
        if mode == "fulfill":
            line.fulfilled += quantity
            line.save(update_fields=["fulfilled"])
        else:
            line.returned += quantity
            line.save(update_fields=["returned"])
    return results


@transaction.atomic
def close_order(*, order, note, user):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.review != Order.Review.APPROVED:
        raise InventoryError("單據核准後才可結單。")
    if order.closed_at or not order.lines.filter(quantity__gt=F("fulfilled")).exists():
        raise InventoryError("此單據已完成或已結單。")
    order.closed_at = timezone.now()
    order.closed_by = user
    order.close_note = note
    order.save(update_fields=["closed_at", "closed_by", "close_note"])
    return order


@transaction.atomic
def transfer_stock(*, product, source, destination, quantity, note, user):
    if source.pk == destination.pk:
        raise InventoryError("來源倉與目的倉須為不同倉庫。")
    balances = {
        warehouse_id: locked_balance(product.pk, warehouse_id)
        for warehouse_id in sorted((source.pk, destination.pk))
    }
    transfer = Transfer.objects.create(
        product=product, source=source, destination=destination, quantity=quantity,
        note=note, created_by=user,
    )
    record_movement(
        balance=balances[source.pk], kind=Movement.Kind.TRANSFER_OUT,
        delta=-quantity, note=note, user=user, transfer=transfer,
    )
    record_movement(
        balance=balances[destination.pk], kind=Movement.Kind.TRANSFER_IN,
        delta=quantity, note=note, user=user, transfer=transfer,
    )
    return transfer


@transaction.atomic
def enter_stock(*, product, warehouse, kind, expected, counted, note, user):
    balance = locked_balance(product.pk, warehouse.pk)
    if balance.quantity != expected:
        raise InventoryError("庫存已變動，請重新查詢目前庫存後再過帳。")
    if counted == balance.quantity:
        raise InventoryError("實盤數量與系統庫存相同。")
    if kind == Movement.Kind.OPENING and balance.movements.exists():
        raise InventoryError("這個商品在此倉已有過帳紀錄，請使用盤點調整。")
    return record_movement(
        balance=balance, kind=kind, delta=counted - balance.quantity, note=note, user=user
    )
