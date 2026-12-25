from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from finance.models import Invoice
from finance.services import apply_credit, issue_invoice, manual_journal, record_payment
from inventory.demo import approve_for_demo, demo_reviewer
from inventory.models import Order, Partner, Product, Warehouse
from inventory.services import create_order, post_order, review_order
from manufacturing.services import change_work_order, complete_batch, create_bom, create_work_order


class Command(BaseCommand):
    help = "Seed an integrated procure-to-pay, manufacturing, and order-to-cash case."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options["operator"], is_active=True).first()
        if user is None or not user.has_perm("inventory.create_purchase_order") or not user.has_perm("inventory.create_sale_order"):
            raise CommandError("請指定具有採購單和銷售單建檔權限的展示帳號。")
        warehouse, created = Warehouse.objects.get_or_create(name="平台展示｜生產與出貨倉")
        if not created:
            self.stdout.write("跨模組展示資料已存在。")
            return
        reviewer = demo_reviewer()
        today = timezone.localdate()
        supplier = Partner.objects.create(kind=Partner.Kind.SUPPLIER, name="平台展示｜北峰原料")
        customer = Partner.objects.create(kind=Partner.Kind.CUSTOMER, name="平台展示｜森旅通路")
        sheet = Product.objects.create(
            sku="ERP-RM-AL", name="鋁片", kind=Product.Kind.RAW, unit="片", standard_cost=Decimal("18"),
        )
        sleeve = Product.objects.create(
            sku="ERP-RM-PK", name="紙套", kind=Product.Kind.RAW, unit="個", standard_cost=Decimal("4"),
        )
        finished = Product.objects.create(
            sku="ERP-FG-ST", name="旅行支架", kind=Product.Kind.FINISHED, unit="組",
            minimum=5, standard_cost=Decimal("45"),
        )
        manual_journal(
            entries=[("1100", Decimal("5000")), ("3100", Decimal("-5000"))],
            booked_on=today, memo="平台展示｜期初銀行存款", user=user,
        )

        purchase = create_order(kind=Order.Kind.PURCHASE, partner=supplier, warehouse=warehouse, note="原料採購",
            lines=[
                {"product": sheet, "quantity": 24, "unit_price": Decimal("20")},
                {"product": sleeve, "quantity": 10, "unit_price": Decimal("5")},
            ], user=user,
        )
        purchase = approve_for_demo(purchase, user, reviewer)
        post_order(order=purchase, mode="fulfill", quantities={item.pk: item.quantity for item in purchase.lines.all()},
            note="整批原料已點收", user=user,
        )
        payable = issue_invoice(order=purchase, kind=Invoice.Kind.CHARGE, issued_on=today,
            due_on=today + timedelta(days=30), note="供應商請款 530 元", user=user,
        )
        record_payment(invoice=payable, amount=Decimal("300"), paid_on=today, reference="DEMO-OUT-01", user=user)

        bom = create_bom(product=finished, version="1.0", note="每組使用鋁片 2 片與紙套 1 個",
            lines=[{"material": sheet, "per_unit": 2}, {"material": sleeve, "per_unit": 1}], user=user,
        )
        work = create_work_order(bom=bom, warehouse=warehouse, planned=12, due_on=today + timedelta(days=7),
            note="第一批組裝", user=user,
        )
        work = change_work_order(order=work, action="release", note="", user=user)
        batch = complete_batch(order=work, quantity=8, note="首批完工 8 組", user=user)

        sale = create_order(kind=Order.Kind.SALE, partner=customer, warehouse=warehouse, note="通路出貨",
            lines=[{"product": finished, "quantity": 5, "unit_price": Decimal("85")}], user=user,
        )
        sale = approve_for_demo(sale, user, reviewer)
        line = sale.lines.get()
        post_order(order=sale, mode="fulfill", quantities={line.pk: 5}, note="通路驗收入庫", user=user)
        receivable = issue_invoice(order=sale, kind=Invoice.Kind.CHARGE, issued_on=today,
            due_on=today + timedelta(days=30), note="首批請款 425 元", user=user,
        )
        post_order(order=sale, mode="return", quantities={line.pk: 1}, note="一組良品退回", user=user)
        credit = issue_invoice(order=sale, kind=Invoice.Kind.CREDIT, issued_on=today, due_on=today,
            note="退貨折讓 85 元", user=user,
        )
        apply_credit(credit=credit, target=receivable, amount=Decimal("85"), applied_on=today, user=user)
        record_payment(invoice=receivable, amount=Decimal("200"), paid_on=today, reference="DEMO-IN-01", user=user)

        replenish = create_order(kind=Order.Kind.PURCHASE, partner=supplier, warehouse=warehouse, note="製令缺紙套 2 個",
            lines=[{"product": sleeve, "quantity": 2, "unit_price": Decimal("5")}], user=user,
        )
        review_order(order=replenish, action="submit", version=replenish.version, note="補足本製令剩餘用料", user=user)
        self.stdout.write(
            f"平台案例已建立。採購 {purchase.number}、銷售 {sale.number}、製令 {work.number}、完工批次 {batch.number}。"
        )
