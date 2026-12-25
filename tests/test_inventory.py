from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import close_old_connections
from django.urls import reverse
from rest_framework.test import APIClient

from inventory.demo import approve_for_demo, demo_reviewer
from inventory.models import Movement, Order, Partner, Product, StockBalance, Transfer, Warehouse
from inventory.services import InventoryError, post_order

pytestmark = pytest.mark.django_db


@pytest.fixture
def operator(django_user_model):
    return django_user_model.objects.create_superuser("erp-test", password="test-only-password")


@pytest.fixture
def api(operator):
    client = APIClient()
    client.force_authenticate(operator)
    return client


@pytest.fixture
def masters():
    return {
        "product": Product.objects.create(sku="A-100", name="測試商品", minimum=2),
        "warehouse": Warehouse.objects.create(name="測試倉"),
        "supplier": Partner.objects.create(name="測試供應商", kind="supplier"),
        "customer": Partner.objects.create(name="測試客戶", kind="customer"),
    }


def add_order(api, masters, kind, quantities):
    response = api.post("/api/orders/", {
        "kind": kind, "warehouse": masters["warehouse"].pk,
        "partner": masters["supplier" if kind == "purchase" else "customer"].pk,
        "lines": [{"product": item.pk, "quantity": qty, "unit_price": "12.50"} for item, qty in quantities],
    }, format="json")
    assert response.status_code == 201, response.data
    order = Order.objects.get(pk=response.data["id"])
    approve_for_demo(order, order.created_by, demo_reviewer())
    return response.data


def post(api, order, mode, quantities):
    return api.post(f"/api/orders/{order['id']}/posting/", {
        "mode": mode, "lines": [{"line": line, "quantity": qty} for line, qty in quantities],
    }, format="json")


def test_partial_receipt_shipment_and_returns(api, masters):
    product = masters["product"]
    purchase = add_order(api, masters, "purchase", [(product, 10)])
    purchase_line = purchase["lines"][0]["id"]
    assert not StockBalance.objects.exists()
    for qty in (4, 6):
        assert post(api, purchase, "fulfill", [(purchase_line, qty)]).status_code == 201

    sale = add_order(api, masters, "sale", [(product, 3)])
    sales_line = sale["lines"][0]["id"]
    assert post(api, sale, "fulfill", [(sales_line, 3)]).status_code == 201
    returned = post(api, sale, "return", [(sales_line, 1)])
    assert returned.status_code == 201
    assert returned.data[0]["order"] == sale["id"]
    assert StockBalance.objects.get().quantity == 8
    assert post(api, sale, "return", [(sales_line, 3)]).status_code == 400
    assert post(api, purchase, "fulfill", [(purchase_line, 1)]).status_code == 400
    assert list(Movement.objects.order_by("id").values_list("delta", flat=True)) == [4, 6, -3, 1]
    assert post(api, purchase, "return", [(purchase_line, 2)]).status_code == 201
    assert StockBalance.objects.get().quantity == 6


def test_multi_line_shipment_rolls_back_when_one_product_is_short(api, masters):
    first = masters["product"]
    second = Product.objects.create(sku="A-200", name="缺貨商品")
    warehouse = masters["warehouse"]
    original = StockBalance.objects.create(product=first, warehouse=warehouse, quantity=5)
    order = add_order(api, masters, "sale", [(first, 1), (second, 1)])
    response = post(api, order, "fulfill", [(line["id"], 1) for line in order["lines"]])
    assert response.status_code == 400
    original.refresh_from_db()
    assert original.quantity == 5
    assert not Movement.objects.exists()
    assert not Order.objects.get(pk=order["id"]).lines.filter(fulfilled__gt=0).exists()


def test_opening_adjustment_and_stale_count(api, masters):
    data = {"product": masters["product"].pk, "warehouse": masters["warehouse"].pk,
            "kind": "opening", "expected": 0, "counted": 12, "note": "期初登錄"}
    endpoint = "/api/movements/stock-entry/"
    opening = api.post(endpoint, data, format="json")
    assert opening.status_code == 201, opening.data
    assert opening.data["order"] is None
    data.update(expected=12, counted=13)
    assert api.post(endpoint, data, format="json").status_code == 400
    data.update(kind="adjustment", expected=0, counted=8)
    assert api.post(endpoint, data, format="json").status_code == 400
    data["expected"] = 12
    assert api.post(endpoint, data, format="json").status_code == 201
    assert StockBalance.objects.get().quantity == 8


def test_browser_pages_and_form_actions(client, operator, masters):
    assert client.get("/").status_code == 302
    assert client.get("/login/").status_code == 200
    client.force_login(operator)
    for path in ("/", "/stock/", "/stock/movements/", "/master/products/",
                 "/master/partners/new/", "/orders/list/purchase/", "/orders/new/purchase/", "/api/docs/"):
        assert client.get(path).status_code == 200, path

    response = client.post("/orders/new/purchase/", {
        "partner": masters["supplier"].pk, "warehouse": masters["warehouse"].pk, "note": "",
        "items-TOTAL_FORMS": 2, "items-INITIAL_FORMS": 0,
        "items-0-product": masters["product"].pk, "items-0-quantity": 10, "items-0-unit_price": "0",
        "items-1-DELETE": "on",
    })
    assert response.status_code == 302
    order = Order.objects.get()
    approve_for_demo(order, operator, demo_reviewer())
    line = order.lines.get()
    assert client.get(response.url).status_code == 200
    path = reverse("order-post-form", args=[order.pk, "fulfill"])
    assert client.get(path).status_code == 200
    assert client.post(path, {f"line_{line.pk}": 10}).status_code == 302
    stock = client.get(f"/stock/?warehouse={masters['warehouse'].pk}")
    assert stock.context["page"].object_list[0].on_hand == 10
    assert client.get(reverse("stock-entry", args=[masters["product"].pk, masters["warehouse"].pk])).status_code == 200
    assert client.get("/stock/movements/").status_code == 200


def test_roles_and_jwt(client, django_user_model, masters):
    call_command("setup_roles")
    user = django_user_model.objects.create_user("buyer", password="test-only-password")
    standalone = APIClient()
    token = standalone.post("/api/token/", {
        "username": user.username, "password": "test-only-password",
    }, format="json")
    assert token.status_code == 200
    standalone.credentials(HTTP_AUTHORIZATION=f"Bearer {token.data['access']}")
    assert standalone.get("/api/products/").status_code == 403

    user.groups.add(Group.objects.get(name="採購人員"))
    assert standalone.get("/api/products/").status_code == 200
    order = add_order(standalone, masters, "purchase", [(masters["product"], 1)])
    assert post(standalone, order, "fulfill", [(order["lines"][0]["id"], 1)]).status_code == 403
    client.force_login(user)
    assert client.get("/orders/new/sale/").status_code == 403
    assert client.get("/orders/new/purchase/").status_code == 200


def test_validation_prevents_duplicate_products_and_wrong_partner(api, masters):
    product = masters["product"]
    endpoint = "/api/orders/"
    line = {"product": product.pk, "quantity": 1, "unit_price": "0"}
    payload = {"kind": "sale", "warehouse": masters["warehouse"].pk,
               "partner": masters["supplier"].pk, "lines": [line]}
    assert api.post(endpoint, payload, format="json").status_code == 400
    payload.update(partner=masters["customer"].pk, lines=[line, line])
    assert api.post(endpoint, payload, format="json").status_code == 400
    assert not Order.objects.exists()
    assert api.post("/api/products/", {"sku": product.sku.lower(), "name": "重複"}, format="json").status_code == 400


def test_transfer_posting_is_atomic_and_traceable(api, client, operator, masters):
    product, source = masters["product"], masters["warehouse"]
    destination = Warehouse.objects.create(name="門市")
    StockBalance.objects.create(product=product, warehouse=source, quantity=5)
    payload = {"product": product.pk, "source": source.pk, "destination": destination.pk,
               "quantity": 7, "note": "門市補貨"}
    assert api.post("/api/transfers/", payload, format="json").status_code == 400
    assert not Transfer.objects.exists()
    assert not Movement.objects.exists()
    assert not StockBalance.objects.filter(warehouse=destination).exists()
    payload["quantity"] = 3
    assert api.post("/api/transfers/", dict(payload, destination=source.pk), format="json").status_code == 400
    result = api.post("/api/transfers/", payload, format="json")
    assert result.status_code == 201, result.data
    transfer = Transfer.objects.get()
    assert list(transfer.movements.order_by("id").values_list("delta", flat=True)) == [-3, 3]
    assert StockBalance.objects.get(warehouse=source).quantity == 2
    assert StockBalance.objects.get(warehouse=destination).quantity == 3
    client.force_login(operator)
    for path in (reverse("transfer-list"), reverse("transfer-create"), reverse("transfer-detail", args=[transfer.pk])):
        assert client.get(path).status_code == 200


def test_partial_order_can_be_closed_without_preventing_existing_returns(api, client, operator, masters):
    order = add_order(api, masters, "purchase", [(masters["product"], 8)])
    line = order["lines"][0]["id"]
    assert post(api, order, "fulfill", [(line, 4)]).status_code == 201
    client.force_login(operator)
    assert client.get(reverse("order-close-form", args=[order["id"]])).status_code == 200
    endpoint = f"/api/orders/{order['id']}/close/"
    assert api.post(endpoint, {"note": ""}, format="json").status_code == 400
    closed = api.post(endpoint, {"note": "供應商停產"}, format="json")
    assert closed.status_code == 200
    assert closed.data["closed_by"] == operator.pk
    assert api.post(endpoint, {"note": "重複結單"}, format="json").status_code == 400
    assert post(api, order, "fulfill", [(line, 1)]).status_code == 400
    assert post(api, order, "return", [(line, 1)]).status_code == 201
    assert StockBalance.objects.get().quantity == 3
    assert not client.get("/orders/list/purchase/?pending=1").context["page"].object_list


@pytest.mark.django_db(transaction=True)
def test_parallel_shipments_cannot_spend_the_same_stock(api, operator, masters):
    product, warehouse = masters["product"], masters["warehouse"]
    StockBalance.objects.create(product=product, warehouse=warehouse, quantity=5)
    orders = [add_order(api, masters, "sale", [(product, 4)]) for _ in range(2)]
    start = Barrier(2)

    def ship(data):
        try:
            order = Order.objects.get(pk=data["id"])
            start.wait(timeout=10)
            post_order(
                order=order, mode="fulfill", quantities={data["lines"][0]["id"]: 4},
                note="", user=operator,
            )
            return "posted"
        except InventoryError:
            return "rejected"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(ship, orders, timeout=20))

    assert sorted(results) == ["posted", "rejected"]
    assert StockBalance.objects.get().quantity == 1
    assert Movement.objects.count() == 1


def test_demo_seed_is_repeatable_and_the_ledger_reconciles(operator):
    call_command("seed_demo", operator=operator.username)
    counts = (Order.objects.count(), Transfer.objects.count(), Movement.objects.count())
    assert counts == (2, 1, 9)
    call_command("seed_demo", operator=operator.username)
    assert (Order.objects.count(), Transfer.objects.count(), Movement.objects.count()) == counts
    assert StockBalance.objects.get(product__sku="DEMO-NB-01", warehouse__name="展示｜台北主倉").quantity == 23
    assert StockBalance.objects.get(product__sku="DEMO-NB-01", warehouse__name="展示｜門市倉").quantity == 8
    call_command("audit_stock")


def test_master_updates_preserve_identifiers(api, client, operator, masters):
    product, supplier = masters["product"], masters["supplier"]
    path = f"/api/products/{product.pk}/"
    changed = api.patch(path, {"name": "新版商品名稱", "minimum": 8}, format="json")
    assert changed.status_code == 200
    assert changed.data["name"] == "新版商品名稱"
    assert api.patch(path, {"unit": "箱"}, format="json").status_code == 400
    assert api.patch(f"/api/partners/{supplier.pk}/", {"kind": "customer"}, format="json").status_code == 400
    client.force_login(operator)
    edit_path = reverse("master-edit", args=["products", product.pk])
    assert client.get(edit_path).status_code == 200
    assert client.post(edit_path, {"sku": "無效改名", "name": "商品更名", "unit": "桶", "minimum": 7}).status_code == 302
    product.refresh_from_db()
    assert (product.sku, product.unit, product.name, product.minimum) == ("A-100", "件", "商品更名", 7)
