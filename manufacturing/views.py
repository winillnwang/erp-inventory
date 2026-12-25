from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from finance.models import Journal
from inventory.models import StockBalance
from inventory.services import InventoryError
from inventory.views import erp_access, movement_log, paginate, require_access

from . import forms, services
from .models import BOM, ProductionBatch, WorkOrder


def editor(request, form, title, back, *, subtitle="", submit="確認", hint=""):
    return render(request, "inventory/form.html", {
        "active": "manufacturing", "form": form, "title": title, "back": back,
        "subtitle": subtitle, "submit": submit, "hint": hint,
    })


@erp_access
def bom_list(request):
    items = BOM.objects.select_related("product")
    search = request.GET.get("q", "").strip()
    if search:
        items = items.filter(Q(product__sku__icontains=search) | Q(product__name__icontains=search))
    return render(request, "manufacturing/boms.html", {
        "active": "manufacturing", "page": paginate(request, items), "search": search,
    })


@erp_access
def bom_detail(request, pk):
    bom = get_object_or_404(BOM.objects.select_related("product"), pk=pk)
    return render(request, "manufacturing/bom_detail.html", {
        "active": "manufacturing", "bom": bom, "lines": bom.lines.select_related("material"),
    })


@erp_access
def bom_create(request):
    require_access(request.user, "manufacturing.add_bom")
    data = request.POST if request.method == "POST" else None
    form = forms.BOMForm(data)
    lines = forms.BOMLines(data, prefix="items")
    if request.method == "POST":
        header_ok, lines_ok = form.is_valid(), lines.is_valid()
        if header_ok and lines_ok:
            rows = [
                {"material": row.cleaned_data["material"], "per_unit": row.cleaned_data["per_unit"]}
                for row in lines if row.cleaned_data and not row.cleaned_data.get("DELETE")
            ]
            try:
                bom = services.create_bom(lines=rows, user=request.user, **form.cleaned_data)
            except InventoryError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "BOM 版本已建立。")
                return redirect("mfg:bom-detail", pk=bom.pk)
    return render(request, "inventory/multi_form.html", {
        "active": "manufacturing", "title": "新增物料清單", "line_title": "投入物料",
        "form": form, "lines": lines, "back": reverse("mfg:boms"), "submit": "建立 BOM",
    })


@erp_access
def work_list(request):
    orders = WorkOrder.objects.select_related("bom__product", "warehouse")
    status = request.GET.get("status", "")
    if status in WorkOrder.Status.values:
        orders = orders.filter(status=status)
    return render(request, "manufacturing/work_orders.html", {
        "active": "manufacturing", "page": paginate(request, orders),
        "status": status, "statuses": WorkOrder.Status.choices,
    })


@erp_access
def work_create(request):
    require_access(request.user, "manufacturing.add_workorder")
    form = forms.WorkOrderForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            order = services.create_work_order(user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{order.number} 草稿已建立。")
            return redirect("mfg:work-detail", pk=order.pk)
    return editor(request, form, "新增製令", reverse("mfg:work-orders"), submit="建立製令",
                  hint="建立製令時會保留所選 BOM 版本的物料用量。")


@erp_access
def work_detail(request, pk):
    order = get_object_or_404(WorkOrder.objects.select_related("bom__product", "warehouse"), pk=pk)
    materials = list(order.materials.select_related("material"))
    stock = dict(StockBalance.objects.filter(
        warehouse=order.warehouse, product_id__in=[row.material_id for row in materials],
    ).values_list("product_id", "quantity"))
    rows = []
    for row in materials:
        needed = order.remaining * row.per_unit
        available = stock.get(row.material_id, 0)
        rows.append((row, needed, available, max(needed - available, 0)))
    return render(request, "manufacturing/work_detail.html", {
        "active": "manufacturing", "order": order, "materials": rows,
        "batches": order.batches.select_related("created_by"), "events": order.events.select_related("created_by"),
    })


@erp_access
def work_action(request, pk, action):
    require_access(request.user, "manufacturing.release_workorder")
    if action not in ("release", "cancel"):
        from django.http import Http404

        raise Http404
    order = get_object_or_404(WorkOrder, pk=pk)
    title = "發放製令" if action == "release" else "結束剩餘製令"
    form = forms.WorkActionForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            services.change_work_order(order=order, action=action, user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{order.number} 變更為{order.get_status_display()}。")
            return redirect("mfg:work-detail", pk=pk)
    return editor(request, form, title, reverse("mfg:work-detail", args=[pk]), subtitle=order.number)


@erp_access
def batch_create(request, pk):
    require_access(request.user, "manufacturing.post_production")
    order = get_object_or_404(WorkOrder.objects.select_related("bom__product"), pk=pk)
    form = forms.BatchForm(request.POST if request.method == "POST" else None, initial={"quantity": order.remaining})
    if request.method == "POST" and form.is_valid():
        try:
            batch = services.complete_batch(order=order, user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{batch.number} 已完成領料及入庫。")
            return redirect("mfg:batch-detail", pk=batch.pk)
    return editor(
        request, form, "完工過帳", reverse("mfg:work-detail", args=[pk]),
        subtitle=f"{order.number} · {order.bom.product} · 剩餘 {order.remaining}",
        submit="確認領料及入庫",
    )


@erp_access
def batch_detail(request, pk):
    batch = get_object_or_404(ProductionBatch.objects.select_related("order__bom__product", "order__warehouse"), pk=pk)
    journal = None
    if request.user.has_perm("finance.view_account"):
        journal = Journal.objects.filter(source="production", source_id=pk).first()
    return render(request, "manufacturing/batch_detail.html", {
        "active": "manufacturing", "batch": batch, "movements": movement_log().filter(batch=batch),
        "journal": journal,
    })
