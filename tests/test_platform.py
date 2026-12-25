from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from finance import services as finance
from finance.models import Invoice, Journal
from inventory import services as inventory
from inventory.models import Movement, Order, Partner, Product, StockBalance, Warehouse
from manufacturing import services as manufacturing
from manufacturing.models import ProductionBatch, WorkOrder

pytestmark = pytest.mark.django_db


@pytest.fixture
def operator(django_user_model):
    return django_user_model.objects.create_superuser("platform-admin")


def test_integrated_demo_retains_quantity_cost_and_ledger_relationships(client, operator):
    call_command("seed_platform", operator=operator.username)
    call_command("seed_platform", operator=operator.username)
    call_command("audit_stock")
    call_command("audit_finance")
    work = WorkOrder.objects.get()
    assert (work.planned, work.produced, work.status) == (12, 8, "released")
    assert list(StockBalance.objects.order_by("product__sku").values_list("quantity", flat=True)) == [4, 8, 2]
    invoices = {(i.order.kind, i.kind): i for i in Invoice.objects.select_related("order")}
    assert invoices["purchase", "charge"].outstanding == Decimal("230.00")
    assert invoices["sale", "charge"].outstanding == Decimal("140.00")
    assert invoices["sale", "credit"].outstanding == 0
    batch = ProductionBatch.objects.get()
    journal = Journal.objects.get(source="production", source_id=batch.pk)
    assert dict(
        (line.account.code, line.debit - line.credit) for line in journal.lines.select_related("account")
    ) == {"1310": Decimal("-320"), "1320": Decimal("360"), "5400": Decimal("-40")}

    counts = Movement.objects.count(), Journal.objects.count(), ProductionBatch.objects.count()
    with pytest.raises(inventory.InventoryError, match="庫存不足"):
        manufacturing.complete_batch(order=work, quantity=4, note="", user=operator)
    work.refresh_from_db()
    assert work.produced == 8
    assert (Movement.objects.count(), Journal.objects.count(), ProductionBatch.objects.count()) == counts

    client.force_login(operator)
    for path in (
        "/", "/finance/", "/finance/invoices/", "/finance/invoices/?kind=purchase", "/finance/journals/",
        f"/finance/journals/{journal.pk}/", "/finance/aging/", "/finance/journals/new/",
        "/manufacturing/", "/manufacturing/boms/", "/manufacturing/boms/new/", "/manufacturing/work/new/",
        reverse("mfg:work-detail", args=[work.pk]), reverse("mfg:batch-detail", args=[batch.pk]),
        reverse("finance:invoice-detail", args=[invoices["sale", "charge"].pk]),
    ):
        assert client.get(path).status_code == 200, path
    assert client.get("/finance/").context["balanced"]
    assert client.get("/finance/aging/").context["total"] == Decimal("140")
    statements = client.get("/finance/statements/")
    assert statements.status_code == 200
    assert statements.context["balanced"] and statements.context["profit"] == Decimal("142")
    exported = client.get("/finance/?format=csv")
    assert exported["Content-Type"].startswith("text/csv") and "科目代碼" in exported.content.decode("utf-8-sig")


def test_review_requires_an_independent_approver_and_current_version(client, django_user_model):
    call_command("setup_roles")
    buyer = django_user_model.objects.create_user("author")
    buyer.groups.add(Group.objects.get(name="採購人員"), Group.objects.get(name="簽核主管"))
    manager = django_user_model.objects.create_user("manager")
    manager.groups.add(Group.objects.get(name="簽核主管"))
    product = Product.objects.create(sku="REVIEW-1", name="零件")
    partner = Partner.objects.create(kind="supplier", name="供應商")
    warehouse = Warehouse.objects.create(name="倉庫")
    draft = {"warehouse": warehouse.pk, "partner": partner.pk,
             "lines": [{"product": product.pk, "quantity": 3, "unit_price": "10.00"}]}
    api = APIClient()
    api.force_authenticate(buyer)
    response = api.post("/api/orders/", dict(draft, kind="purchase"), format="json")
    assert response.status_code == 201
    order = Order.objects.get()
    endpoint = f"/api/orders/{order.pk}/review/"
    assert api.post(endpoint, {"action": "submit", "version": 1}, format="json").status_code == 200
    assert api.post(endpoint, {"action": "approve", "version": 2}, format="json").status_code == 403
    with pytest.raises(inventory.InventoryError, match="核准"):
        inventory.post_order(order=order, mode="fulfill", quantities={order.lines.get().pk: 1}, note="", user=buyer)

    api.force_authenticate(manager)
    assert api.post(endpoint, {"action": "return", "version": 2}, format="json").status_code == 400
    assert api.post(endpoint, {"action": "return", "version": 2, "note": "數量需修正"}, format="json").status_code == 200
    api.force_authenticate(buyer)
    draft["lines"][0]["quantity"] = 4
    assert api.put(f"/api/orders/{order.pk}/draft/", dict(draft, version=2), format="json").status_code == 400
    assert api.put(f"/api/orders/{order.pk}/draft/", dict(draft, version=3), format="json").status_code == 200
    assert api.post(endpoint, {"action": "submit", "version": 4}, format="json").status_code == 200
    api.force_authenticate(manager)
    assert api.post(endpoint, {"action": "approve", "version": 5}, format="json").status_code == 200
    order.refresh_from_db()
    assert order.review == "approved"
    assert order.events.get(version=2).snapshot["lines"][0]["qty"] == 3
    assert order.events.get(version=5).snapshot["lines"][0]["qty"] == 4
    client.force_login(buyer)
    assert client.get("/finance/").status_code == 403


def test_finance_and_manufacturing_api_share_operations(operator):
    call_command("seed_platform", operator=operator.username)
    api = APIClient()
    api.force_authenticate(operator)
    for path in ("/api/invoices/", "/api/journals/", "/api/boms/", "/api/work-orders/", "/api/production-batches/"):
        assert api.get(path).status_code == 200
    invoice = Invoice.objects.get(order__kind="purchase")
    paid = api.post(f"/api/invoices/{invoice.pk}/pay/", {
        "amount": "20", "reference": "API-20", "paid_on": timezone.localdate().isoformat(),
    }, format="json")
    assert paid.status_code == 201, paid.data
    invoice.refresh_from_db()
    assert invoice.outstanding == Decimal("210")
    work = WorkOrder.objects.get()
    made = api.post(f"/api/work-orders/{work.pk}/production/", {"quantity": 1}, format="json")
    assert made.status_code == 201, made.data
    work.refresh_from_db()
    assert work.produced == 9
    call_command("audit_finance")


def test_direct_control_postings_and_overpayment_are_rejected(operator):
    today = timezone.localdate()
    with pytest.raises(inventory.InventoryError, match="控制科目"):
        finance.manual_journal(entries=[("1200", Decimal("100")), ("4100", Decimal("-100"))],
                               booked_on=today, memo="不合法", user=operator)
    with pytest.raises(inventory.InventoryError, match="不平衡"):
        finance.manual_journal(entries=[("1100", Decimal("100")), ("3100", Decimal("-90"))],
                               booked_on=today, memo="不平衡", user=operator)
    posted = finance.manual_journal(entries=[("1100", Decimal("100")), ("3100", Decimal("-100"))],
                                    booked_on=today, memo="期初", user=operator)
    assert finance.reverse_manual(journal=posted, memo="測試沖銷", user=operator).reversal_of == posted
    with pytest.raises(inventory.InventoryError, match="尚未沖銷"):
        finance.reverse_manual(journal=posted, memo="重複", user=operator)

    call_command("seed_platform", operator=operator.username)
    receivable = Invoice.objects.get(order__kind="sale", kind="charge")
    with pytest.raises(inventory.InventoryError, match="尚可"):
        finance.record_payment(invoice=receivable, amount=Decimal("140.01"), paid_on=today,
                               reference="超收", user=operator)
    with pytest.raises(inventory.InventoryError, match="相同"):
        finance.record_payment(invoice=receivable, amount=Decimal("1"), paid_on=today,
                               reference="DEMO-IN-01", user=operator)
