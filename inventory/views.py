from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import BigIntegerField, Exists, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import forms, services
from .models import Movement, Order, OrderLine, Partner, Product, StockBalance, Transfer, Warehouse

def erp_access(view):
    return login_required(permission_required("inventory.view_product", raise_exception=True)(view))


def require_access(user, permission):
    if not user.has_perm("inventory.view_product") or not user.has_perm(permission):
        raise PermissionDenied


def order_kind(kind):
    try:
        return Order.Kind(kind)
    except ValueError as error:
        raise Http404 from error


def orders_with_status():
    pending = OrderLine.objects.filter(order_id=OuterRef("pk"), quantity__gt=F("fulfilled"))
    fulfilled = OrderLine.objects.filter(order_id=OuterRef("pk"), fulfilled__gt=0)
    return Order.objects.select_related("partner", "warehouse", "closed_by").annotate(
        pending=Exists(pending), has_fulfilled=Exists(fulfilled),
    )


def stock_products(warehouse=None):
    totals = StockBalance.objects.filter(product_id=OuterRef("pk"))
    if warehouse is not None:
        totals = totals.filter(warehouse=warehouse)
    totals = totals.order_by().values("product_id").annotate(total=Sum("quantity")).values("total")
    return Product.objects.annotate(
        on_hand=Coalesce(Subquery(totals, output_field=BigIntegerField()), Value(0), output_field=BigIntegerField())
    )


def movement_log():
    return Movement.objects.select_related(
        "balance__product", "balance__warehouse", "line__order", "created_by", "transfer"
    )


def paginate(request, items):
    return Paginator(items, 30).get_page(request.GET.get("page"))


@erp_access
def dashboard(request):
    orders = orders_with_status()
    low_stock = stock_products().filter(on_hand__lt=F("minimum"))
    return render(request, "inventory/dashboard.html", {
        "active": "dashboard", "products": Product.objects.count(),
        "pending_purchase": orders.filter(kind=Order.Kind.PURCHASE, pending=True, closed_at__isnull=True).count(),
        "pending_sale": orders.filter(kind=Order.Kind.SALE, pending=True, closed_at__isnull=True).count(),
        "low_count": low_stock.count(), "low_stock": low_stock[:6], "recent": orders[:6],
    })


@erp_access
def order_list(request, kind):
    kind = order_kind(kind)
    orders = orders_with_status().filter(kind=kind)
    search = request.GET.get("q", "").strip()
    if search:
        filters = Q(partner__name__icontains=search)
        number = search.upper().removeprefix("PO-" if kind == Order.Kind.PURCHASE else "SO-")
        if number.isascii() and number.isdecimal() and len(number) <= 18:
            filters |= Q(pk=int(number))
        orders = orders.filter(filters)
    if request.GET.get("pending") == "1":
        orders = orders.filter(pending=True, closed_at__isnull=True)
    return render(request, "inventory/orders.html", {
        "active": kind, "kind": kind, "page": paginate(request, orders), "search": search,
        "can_create": request.user.has_perm(services.create_permission(kind)),
    })


@erp_access
def order_create(request, kind):
    kind = order_kind(kind)
    require_access(request.user, services.create_permission(kind))
    data = request.POST if request.method == "POST" else None
    form = forms.OrderForm(data, kind=kind)
    lines = forms.OrderLines(data, prefix="items", initial=[{"quantity": 1, "unit_price": 0}])
    if request.method == "POST":
        form_valid = form.is_valid()
        lines_valid = lines.is_valid()
        if form_valid and lines_valid:
            rows = [
                {field: row.cleaned_data[field] for field in ("product", "quantity", "unit_price")}
                for row in lines if row.cleaned_data and not row.cleaned_data.get("DELETE")
            ]
            try:
                order = services.create_order(kind=kind, lines=rows, user=request.user, **form.cleaned_data)
            except services.InventoryError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"{order.number} 已建立。")
                return redirect("order-detail", pk=order.pk)
    return render(request, "inventory/order_form.html", {
        "active": kind, "kind": kind, "form": form, "lines": lines,
    })


@erp_access
def order_detail(request, pk):
    order = get_object_or_404(orders_with_status(), pk=pk)
    lines = list(order.lines.select_related("product"))
    return render(request, "inventory/order_detail.html", {
        "active": order.kind, "order": order, "lines": lines,
        "can_return": any(line.returnable for line in lines),
        "can_close": order.pending and not order.closed_at and request.user.has_perm(
            services.create_permission(order.kind)
        ),
        "total": sum(line.subtotal for line in lines),
        "movements": movement_log().filter(line__order=order),
    })


@erp_access
def order_posting(request, pk, mode):
    require_access(request.user, "inventory.post_order")
    order = get_object_or_404(Order.objects.select_related("partner", "warehouse"), pk=pk)
    posting = services.POSTING_KINDS.get((order.kind, mode))
    if not posting:
        raise Http404
    title = posting[0].label
    data = request.POST if request.method == "POST" else None
    lines = order.lines.select_related("product")
    if order.closed_at and mode == "fulfill":
        lines = lines.none()
    form = forms.PostingForm(data, lines=lines, mode=mode)
    if request.method == "POST" and form.is_valid():
        try:
            services.post_order(
                order=order, mode=mode, quantities=form.quantities(),
                note=form.cleaned_data["note"], user=request.user,
            )
        except services.InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{order.number} 已完成{title}。")
            return redirect("order-detail", pk=order.pk)
    return render(request, "inventory/form.html", {
        "active": order.kind, "title": title, "subtitle": f"{order.number} · {order.warehouse}",
        "form": form, "back": reverse("order-detail", args=[order.pk]),
        "submit": "確認過帳" if form.line_ids else None,
        "hint": "" if form.line_ids else "目前沒有可過帳的明細。",
    })


@erp_access
def order_close(request, pk):
    order = get_object_or_404(orders_with_status(), pk=pk)
    require_access(request.user, services.create_permission(order.kind))
    form = forms.OrderCloseForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            services.close_order(order=order, user=request.user, **form.cleaned_data)
        except services.InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{order.number} 已結單。")
            return redirect("order-detail", pk=order.pk)
    return render(request, "inventory/form.html", {
        "active": order.kind, "title": "結束未完成數量", "subtitle": order.number,
        "form": form, "back": reverse("order-detail", args=[order.pk]),
        "submit": "確認結單" if order.pending and not order.closed_at else None,
        "hint": "結單後停止收貨或出貨，已過帳品項仍可退貨。",
    })


@erp_access
def transfer_list(request):
    transfers = Transfer.objects.select_related("product", "source", "destination")
    return render(request, "inventory/transfers.html", {
        "active": "stock", "page": paginate(request, transfers),
    })


@erp_access
def transfer_create(request):
    require_access(request.user, "inventory.add_transfer")
    form = forms.TransferForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            transfer = services.transfer_stock(user=request.user, **form.cleaned_data)
        except services.InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{transfer.number} 已過帳。")
            return redirect("transfer-detail", pk=transfer.pk)
    return render(request, "inventory/form.html", {
        "active": "stock", "title": "新增跨倉調撥", "form": form,
        "back": reverse("transfer-list"), "submit": "確認過帳",
    })


@erp_access
def transfer_detail(request, pk):
    transfer = get_object_or_404(
        Transfer.objects.select_related("product", "source", "destination", "created_by"), pk=pk
    )
    return render(request, "inventory/transfer_detail.html", {
        "active": "stock", "transfer": transfer, "movements": movement_log().filter(transfer=transfer),
    })


@erp_access
def stock_list(request):
    warehouses = list(Warehouse.objects.all())
    warehouse = next((item for item in warehouses if str(item.pk) == request.GET.get("warehouse")), None)
    products = stock_products(warehouse)
    search = request.GET.get("q", "").strip()
    if search:
        products = products.filter(Q(sku__icontains=search) | Q(name__icontains=search))
    if request.GET.get("low") == "1":
        products = products.filter(on_hand__lt=F("minimum"))
    return render(request, "inventory/stock.html", {
        "active": "stock", "page": paginate(request, products), "warehouses": warehouses,
        "warehouse": warehouse, "search": search,
    })


@erp_access
def stock_entry(request, product_id, warehouse_id):
    require_access(request.user, "inventory.adjust_stock")
    product = get_object_or_404(Product, pk=product_id)
    warehouse = get_object_or_404(Warehouse, pk=warehouse_id)
    balance = StockBalance.objects.filter(product=product, warehouse=warehouse).first()
    quantity = balance.quantity if balance else 0
    form = forms.StockEntryForm(
        request.POST if request.method == "POST" else None,
        initial={"expected": quantity, "counted": quantity, "kind": Movement.Kind.ADJUSTMENT},
    )
    back = f"{reverse('stock-list')}?warehouse={warehouse.pk}"
    if request.method == "POST" and form.is_valid():
        try:
            services.enter_stock(product=product, warehouse=warehouse, user=request.user, **form.cleaned_data)
        except services.InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "庫存異動已過帳。")
            return redirect(back)
    return render(request, "inventory/form.html", {
        "active": "stock", "title": "登錄庫存異動", "form": form, "back": back, "submit": "確認過帳",
        "subtitle": f"{product} · {warehouse} · 目前庫存 {quantity} {product.unit}",
    })


@erp_access
def movement_list(request):
    movements = movement_log()
    warehouse = request.GET.get("warehouse", "")
    warehouses = list(Warehouse.objects.all())
    if warehouse in {str(item.pk) for item in warehouses}:
        movements = movements.filter(balance__warehouse_id=warehouse)
    return render(request, "inventory/movements.html", {
        "active": "stock", "page": paginate(request, movements),
        "warehouses": warehouses, "selected_warehouse": warehouse,
    })


MASTER_FORMS = {
    "products": ("商品", Product, forms.ProductForm),
    "partners": ("往來對象", Partner, forms.PartnerForm),
    "warehouses": ("倉庫", Warehouse, forms.WarehouseForm),
}


@erp_access
def master_list(request, section):
    try:
        title, model, _ = MASTER_FORMS[section]
    except KeyError as error:
        raise Http404 from error
    return render(request, "inventory/master.html", {
        "active": "master", "section": section, "title": title,
        "can_create": request.user.has_perm(f"inventory.add_{model._meta.model_name}"),
        "can_edit": request.user.has_perm(f"inventory.change_{model._meta.model_name}"),
        "page": paginate(request, model.objects.all()),
    })


@erp_access
def master_edit(request, section, pk):
    return master_form(request, section, pk=pk)


@erp_access
def master_create(request, section):
    return master_form(request, section)


def master_form(request, section, pk=None):
    try:
        title, model, form_type = MASTER_FORMS[section]
    except KeyError as error:
        raise Http404 from error
    permission = "change" if pk is not None else "add"
    require_access(request.user, f"inventory.{permission}_{model._meta.model_name}")
    instance = get_object_or_404(model, pk=pk) if pk is not None else None
    action = "編輯" if instance else "新增"
    form = form_type(request.POST if request.method == "POST" else None, instance=instance)
    if instance:
        for name in getattr(form_type, "immutable_fields", ()):
            form.fields[name].disabled = True
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except IntegrityError:
            form.add_error(None, "資料與現有紀錄重複。")
        else:
            messages.success(request, f"{title}已儲存。")
            return redirect("master-list", section=section)
    return render(request, "inventory/form.html", {
        "active": "master", "title": f"{action}{title}", "form": form, "submit": "儲存",
        "back": reverse("master-list", args=[section]),
    })
