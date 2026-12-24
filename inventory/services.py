from django.db import transaction

from .models import Movement, Order, OrderLine, Partner, StockBalance


class InventoryError(Exception):
    pass


def create_permission(kind):
    return f"inventory.create_{kind}_order"


def available_to_post(line, mode):
    return line.remaining if mode == "fulfill" else line.returnable


@transaction.atomic
def create_order(*, kind, partner, warehouse, note, lines, user):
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
    order = Order.objects.create(
        kind=kind, partner=partner, warehouse=warehouse, note=note, created_by=user
    )
    OrderLine.objects.bulk_create([OrderLine(order=order, **line) for line in lines])
    return order


def locked_balance(product_id, warehouse_id):
    balance, _ = StockBalance.objects.select_for_update().get_or_create(
        product_id=product_id, warehouse_id=warehouse_id
    )
    return balance


def record_movement(*, balance, kind, delta, note, user, line=None):
    resulting_quantity = balance.quantity + delta
    if resulting_quantity < 0:
        raise InventoryError(f"庫存不足。目前有 {balance.quantity}，本次需扣除 {-delta}。")
    balance.quantity = resulting_quantity
    balance.save(update_fields=["quantity"])
    return Movement.objects.create(
        balance=balance, line=line, kind=kind, delta=delta,
        resulting_quantity=resulting_quantity, note=note, created_by=user,
    )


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
