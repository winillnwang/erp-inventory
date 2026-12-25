from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Case, F, IntegerField, Sum, When
from django.utils import timezone

from inventory.models import Movement, Order, Product
from inventory.services import InventoryError

from .models import Account, CreditApplication, Invoice, InvoiceLine, Journal, JournalLine, Payment

ZERO = Decimal("0.00")
MAX_ENTRY = Decimal("9999999999999999999999.99")
STOCK_ACCOUNTS = {Product.Kind.TRADE: "1300", Product.Kind.RAW: "1310", Product.Kind.FINISHED: "1320"}
CONTROL_ACCOUNTS = {"1200", "2100", "2150", *STOCK_ACCOUNTS.values()}


@transaction.atomic
def post_journal(*, source, source_id=None, memo, entries, user, booked_on=None, reversal_of=None):
    totals = defaultdict(lambda: ZERO)
    for code, signed in entries:
        totals[code] += signed
    totals = {code: amount for code, amount in totals.items() if amount}
    if len(totals) < 2 or sum(totals.values(), ZERO):
        raise InventoryError("傳票借貸不平衡，或缺少借貸分錄。")
    if any(abs(amount) > MAX_ENTRY for amount in totals.values()):
        raise InventoryError("分錄金額超出總帳可記錄的範圍。")

    accounts = Account.objects.in_bulk(totals, field_name="code")
    if accounts.keys() != totals.keys():
        raise InventoryError("缺少會計科目，請先執行會計科目初始化。")
    journal = Journal.objects.create(
        booked_on=booked_on or timezone.localdate(), memo=memo, source=source,
        source_id=source_id, created_by=user, reversal_of=reversal_of,
    )
    JournalLine.objects.bulk_create([
        JournalLine(journal=journal, account=accounts[code], debit=max(amount, ZERO), credit=max(-amount, ZERO))
        for code, amount in sorted(totals.items())
    ])
    return journal


def post_stock_movement(movement):
    kind = movement.kind
    stock = movement.unit_cost * movement.delta
    stock_account = STOCK_ACCOUNTS[movement.balance.product.kind]
    if kind in (Movement.Kind.RECEIPT, Movement.Kind.PURCHASE_RETURN):
        purchase = movement.line.unit_price * movement.delta
        entries = [(stock_account, stock), ("2150", -purchase), ("5200", purchase - stock)]
    elif kind in (Movement.Kind.SHIPMENT, Movement.Kind.SALES_RETURN):
        entries = [(stock_account, stock), ("5100", -stock)]
    elif kind == Movement.Kind.OPENING:
        entries = [(stock_account, stock), ("3100", -stock)]
    elif kind == Movement.Kind.ADJUSTMENT:
        entries = [(stock_account, stock), ("5300", -stock)]
    else:
        return None
    if not any(amount for _, amount in entries):
        return None
    # A legacy item with no standard cost remains quantity-only until a valued SKU is used.
    if movement.unit_cost == ZERO and movement.line_id:
        return None
    return post_journal(
        source="inventory", source_id=movement.pk, memo=f"{movement.get_kind_display()} · 異動 #{movement.pk}",
        entries=entries, user=movement.created_by,
    )


def post_production_journal(batch, movements, user):
    totals = defaultdict(lambda: ZERO)
    for movement in movements:
        totals[STOCK_ACCOUNTS[movement.balance.product.kind]] += movement.unit_cost * movement.delta
    totals["5400"] = -sum(totals.values(), ZERO)
    if any(totals.values()):
        return post_journal(
            source="production", source_id=batch.pk, memo=f"{batch.number} · 標準成本結轉",
            entries=totals.items(), user=user,
        )
    return None


@transaction.atomic
def issue_invoice(*, order, kind, issued_on, due_on, note, user):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.review != Order.Review.APPROVED:
        raise InventoryError("單據核准並完成收出貨後才可請款。")
    if due_on < issued_on or issued_on > timezone.localdate():
        raise InventoryError("請確認入帳與到期日期。")
    if kind not in Invoice.Kind.values:
        raise InventoryError("請選擇請款或折讓。")

    billed = {
        record["order_line_id"]: record["net"]
        for record in InvoiceLine.objects.filter(order_line__order=order)
        .values("order_line_id")
        .annotate(net=Sum(Case(
            When(invoice__kind=Invoice.Kind.CREDIT, then=-F("quantity")),
            default=F("quantity"), output_field=IntegerField(),
        )))
    }
    items = []
    for line in order.lines.select_related("product"):
        outstanding = line.fulfilled - line.returned - billed.get(line.pk, 0)
        quantity = outstanding if kind == Invoice.Kind.CHARGE else -outstanding
        if quantity > 0 and line.unit_price:
            if order.kind == Order.Kind.PURCHASE and line.product.standard_cost == ZERO:
                raise InventoryError(f"{line.product}的標準成本未建立，無法核對暫估應付。")
            items.append((line, quantity))
    if not items:
        raise InventoryError("沒有尚未入帳的收出貨或退貨數量。")

    latest = Movement.objects.filter(line_id__in=[line.pk for line, _ in items]).order_by("-created_at").first()
    if latest and issued_on < timezone.localdate(latest.created_at):
        raise InventoryError("入帳日須等於或晚於本次明細最後一次庫存過帳日。")
    total = sum((line.unit_price * quantity for line, quantity in items), ZERO)
    invoice = Invoice.objects.create(
        order=order, partner=order.partner, kind=kind, issued_on=issued_on, due_on=due_on,
        total=total, note=note, created_by=user,
    )
    InvoiceLine.objects.bulk_create([
        InvoiceLine(invoice=invoice, order_line=line, quantity=quantity, unit_price=line.unit_price)
        for line, quantity in items
    ])
    signed = total if kind == Invoice.Kind.CHARGE else -total
    entries = [("1200", signed), ("4100", -signed)] if order.kind == Order.Kind.SALE else [
        ("2150", signed), ("2100", -signed)
    ]
    post_journal(
        source="invoice", source_id=invoice.pk, memo=f"{invoice.number} · {order.number}",
        entries=entries, user=user, booked_on=issued_on,
    )
    return invoice


@transaction.atomic
def record_payment(*, invoice, amount, paid_on, reference, user):
    invoice = Invoice.objects.select_for_update(of=("self",)).select_related("order").get(pk=invoice.pk)
    if not ZERO < amount <= invoice.outstanding:
        raise InventoryError(f"本單尚可收付款 {invoice.outstanding:,.2f} 元。")
    if not invoice.issued_on <= paid_on <= timezone.localdate():
        raise InventoryError("收付款日期須介於入帳日與今天之間。")
    if invoice.payments.filter(reference=reference).exists():
        raise InventoryError("此單據已使用相同的付款參考號。")
    payment = Payment.objects.create(
        invoice=invoice, amount=amount, paid_on=paid_on, reference=reference, created_by=user,
    )
    invoice.settled += amount
    invoice.save(update_fields=["settled"])
    signed = amount if invoice.kind == Invoice.Kind.CHARGE else -amount
    entries = [("1100", signed), ("1200", -signed)] if invoice.order.kind == Order.Kind.SALE else [
        ("2100", signed), ("1100", -signed)
    ]
    post_journal(
        source="payment", source_id=payment.pk, memo=f"{payment.number} · {invoice.number}",
        entries=entries, user=user, booked_on=paid_on,
    )
    return payment


@transaction.atomic
def apply_credit(*, credit, target, amount, applied_on, user):
    locked = {
        record.pk: record
        for record in Invoice.objects.select_for_update().filter(pk__in=[credit.pk, target.pk]).order_by("pk")
    }
    credit, target = locked[credit.pk], locked[target.pk]
    if credit.kind != Invoice.Kind.CREDIT or target.kind != Invoice.Kind.CHARGE or credit.order_id != target.order_id:
        raise InventoryError("折讓僅能沖抵同一張來源單據的請款。")
    if not max(credit.issued_on, target.issued_on) <= applied_on <= timezone.localdate():
        raise InventoryError("沖抵日期須介於兩筆單據的入帳日與今天之間。")
    if not ZERO < amount <= min(credit.outstanding, target.outstanding):
        raise InventoryError("沖抵金額超過可用折讓或請款餘額。")
    application = CreditApplication.objects.create(
        credit=credit, target=target, amount=amount, applied_on=applied_on, created_by=user,
    )
    for document in (credit, target):
        document.settled += amount
        document.save(update_fields=["settled"])
    return application


def manual_journal(*, entries, booked_on, memo, user):
    if booked_on > timezone.localdate():
        raise InventoryError("入帳日期不可晚於今天。")
    if any(code in CONTROL_ACCOUNTS for code, _ in entries):
        raise InventoryError("存貨與應收應付控制科目須透過來源單據過帳。")
    return post_journal(source="manual", memo=memo, entries=entries, user=user, booked_on=booked_on)


@transaction.atomic
def reverse_manual(*, journal, memo, user):
    journal = Journal.objects.select_for_update().get(pk=journal.pk)
    if journal.source != "manual" or hasattr(journal, "reversal"):
        raise InventoryError("只可沖銷尚未沖銷的手動傳票。")
    entries = [(line.account.code, line.credit - line.debit) for line in journal.lines.select_related("account")]
    return post_journal(
        source="reversal", memo=memo, entries=entries, user=user, reversal_of=journal,
    )
