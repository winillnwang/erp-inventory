from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from inventory.demo import approve_for_demo, demo_reviewer
from inventory.models import Movement, Order, Partner, Product, Warehouse
from inventory.services import close_order, create_order, enter_stock, post_order, transfer_stock


class Command(BaseCommand):
    help = "Create a reproducible set of fictional ERP records in the current database."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True, help="Existing username shown in the audit trail.")

    @transaction.atomic
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options["operator"], is_active=True).first()
        if user is None:
            raise CommandError("請指定一個已存在且啟用的操作帳號。")

        main, created = Warehouse.objects.get_or_create(name="展示｜台北主倉")
        if not created:
            self.stdout.write("展示資料已存在。")
            return
        shop = Warehouse.objects.create(name="展示｜門市倉")
        supplier = Partner.objects.create(kind=Partner.Kind.SUPPLIER, name="展示｜青禾文具供應")
        customer = Partner.objects.create(kind=Partner.Kind.CUSTOMER, name="展示｜島嶼選物")
        notebook = Product.objects.create(sku="DEMO-NB-01", name="方格筆記本", unit="本", minimum=35)
        pen = Product.objects.create(sku="DEMO-PEN-01", name="細字墨水筆", unit="支", minimum=20)
        folder = Product.objects.create(sku="DEMO-FLD-01", name="牛皮文件夾", unit="個", minimum=10)
        reviewer = demo_reviewer()

        for product, qty in ((notebook, 12), (pen, 40), (folder, 12)):
            enter_stock(
                product=product, warehouse=main, kind=Movement.Kind.OPENING,
                expected=0, counted=qty, note="展示｜建帳期初盤點", user=user,
            )
        purchase = create_order(
            kind=Order.Kind.PURCHASE, partner=supplier, warehouse=main, note="展示｜第一批採購",
            lines=[{"product": notebook, "quantity": 40, "unit_price": Decimal("45.00")}], user=user,
        )
        purchase = approve_for_demo(purchase, user, reviewer)
        post_order(
            order=purchase, mode="fulfill", quantities={purchase.lines.get().pk: 24},
            note="展示｜首批到貨 24 本", user=user,
        )
        sale = create_order(
            kind=Order.Kind.SALE, partner=customer, warehouse=main, note="展示｜批發出貨",
            lines=[{"product": notebook, "quantity": 8, "unit_price": Decimal("80.00")}], user=user,
        )
        sale = approve_for_demo(sale, user, reviewer)
        sale_line = sale.lines.get()
        post_order(order=sale, mode="fulfill", quantities={sale_line.pk: 6}, note="展示｜分批出貨", user=user)
        post_order(order=sale, mode="return", quantities={sale_line.pk: 1}, note="展示｜拆單退回一件良品", user=user)
        close_order(order=sale, note="展示｜客戶取消剩餘 2 本", user=user)
        transfer = transfer_stock(
            product=notebook, source=main, destination=shop, quantity=8, note="展示｜門市補貨", user=user,
        )
        enter_stock(
            product=folder, warehouse=main, kind=Movement.Kind.ADJUSTMENT,
            expected=12, counted=9, note="展示｜實盤發現 3 個差異", user=user,
        )
        self.stdout.write(
            f"展示資料已建立。採購 {purchase.number}、銷售 {sale.number}、調撥 {transfer.number}。"
        )
