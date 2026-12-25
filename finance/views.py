import csv
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F, Prefetch, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from inventory.models import Order
from inventory.services import InventoryError
from inventory.views import paginate

from . import forms, services
from .models import Account, CreditApplication, Invoice, Journal, Payment


def finance_access(view):
    @wraps(view)
    @login_required
    def allowed(request, *args, **kwargs):
        require(request, "view_account")
        return view(request, *args, **kwargs)

    return allowed


def require(request, permission):
    if not request.user.has_perm(f"finance.{permission}"):
        raise PermissionDenied


def editor(request, form, title, back, *, subtitle="", submit="確認過帳", hint=""):
    return render(request, "inventory/form.html", {
        "active": "finance", "form": form, "title": title, "back": back,
        "subtitle": subtitle, "submit": submit, "hint": hint,
    })


@finance_access
def invoice_list(request):
    kind = request.GET.get("kind", Order.Kind.SALE)
    if kind not in Order.Kind.values:
        kind = Order.Kind.SALE
    invoices = Invoice.objects.filter(order__kind=kind).select_related("order", "partner")
    unpaid = request.GET.get("outstanding") == "1"
    if unpaid:
        invoices = invoices.filter(total__gt=F("settled"))
    return render(request, "finance/invoices.html", {
        "active": "finance", "kind": kind, "page": paginate(request, invoices), "unpaid": unpaid,
    })


@finance_access
def invoice_create(request, pk):
    require(request, "add_invoice")
    order = get_object_or_404(Order.objects.select_related("partner"), pk=pk)
    form = forms.InvoiceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            invoice = services.issue_invoice(order=order, user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{invoice.number} 已入帳。")
            return redirect("finance:invoice-detail", pk=invoice.pk)
    return editor(
        request, form, "建立請款或折讓", reverse("order-detail", args=[order.pk]),
        subtitle=f"{order.number} · {order.partner}",
        hint="系統依已過帳的收出貨、退貨及歷次請款計算本次可入帳數量。",
    )


@finance_access
def invoice_detail(request, pk):
    invoice = get_object_or_404(Invoice.objects.select_related("order", "partner"), pk=pk)
    payments = list(invoice.payments.select_related("created_by"))
    payment_journals = {
        item.source_id: item for item in Journal.objects.filter(
            source="payment", source_id__in=[payment.pk for payment in payments],
        )
    }
    return render(request, "finance/invoice_detail.html", {
        "active": "finance", "invoice": invoice,
        "lines": invoice.lines.select_related("order_line__product"),
        "payments": [(payment, payment_journals.get(payment.pk)) for payment in payments],
        "credits": invoice.credit_applications.select_related("target__order"),
        "applied": invoice.applied_credits.select_related("credit__order"),
        "journal": Journal.objects.filter(source="invoice", source_id=invoice.pk).first(),
    })


@finance_access
def payment_create(request, pk):
    require(request, "add_payment")
    invoice = get_object_or_404(Invoice.objects.select_related("order"), pk=pk)
    form = forms.PaymentForm(
        request.POST if request.method == "POST" else None, initial={"amount": invoice.outstanding},
    )
    if request.method == "POST" and form.is_valid():
        try:
            payment = services.record_payment(invoice=invoice, user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{payment.number} 已入帳。")
            return redirect("finance:invoice-detail", pk=invoice.pk)
    return editor(request, form, "登錄收付款", reverse("finance:invoice-detail", args=[pk]),
                  subtitle=f"{invoice.number} · 未沖銷 {invoice.outstanding:,.2f} 元")


@finance_access
def credit_apply(request, pk):
    require(request, "add_creditapplication")
    credit = get_object_or_404(Invoice.objects.select_related("order"), pk=pk, kind=Invoice.Kind.CREDIT)
    form = forms.CreditForm(request.POST if request.method == "POST" else None, credit=credit)
    if request.method == "POST" and form.is_valid():
        try:
            services.apply_credit(credit=credit, user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "折讓已沖抵請款。")
            return redirect("finance:invoice-detail", pk=credit.pk)
    return editor(request, form, "折讓沖抵", reverse("finance:invoice-detail", args=[pk]),
                  subtitle=f"{credit.number} · 可用餘額 {credit.outstanding:,.2f} 元")


def period(request):
    form = forms.PeriodForm(request.GET or None)
    values = form.cleaned_data if form.is_valid() else {}
    return form, values.get("start"), values.get("end")


@finance_access
def journals(request):
    form, start, end = period(request)
    journals = Journal.objects.select_related("created_by").annotate(total=Sum("lines__debit")).order_by("-booked_on", "-id")
    if start:
        journals = journals.filter(booked_on__gte=start)
    if end:
        journals = journals.filter(booked_on__lte=end)
    return render(request, "finance/journals.html", {
        "active": "finance", "page": paginate(request, journals), "form": form,
    })


@finance_access
def journal_detail(request, pk):
    journal = get_object_or_404(Journal.objects.select_related("created_by", "reversal_of"), pk=pk)
    sources = {
        "invoice": ("finance:invoice-detail", journal.source_id),
        "inventory": ("movement-list", None),
        "production": ("mfg:batch-detail", journal.source_id),
    }
    source_url = None
    if journal.source in sources:
        name, target = sources[journal.source]
        source_url = reverse(name, args=[target] if target else [])
        if journal.source == "inventory":
            source_url += f"?movement={journal.source_id}"
    if journal.source == "payment":
        payment = Payment.objects.filter(pk=journal.source_id).first()
        if payment:
            source_url = reverse("finance:invoice-detail", args=[payment.invoice_id])
    return render(request, "finance/journal_detail.html", {
        "active": "finance", "journal": journal, "lines": journal.lines.select_related("account"),
        "source_url": source_url,
    })


@finance_access
def journal_create(request):
    require(request, "post_manual_journal")
    data = request.POST if request.method == "POST" else None
    form = forms.ManualJournalForm(data)
    lines = forms.JournalLines(data, prefix="items")
    if request.method == "POST":
        header_ok, lines_ok = form.is_valid(), lines.is_valid()
        if header_ok and lines_ok:
            rows = [row.cleaned_data for row in lines if row.cleaned_data and not row.cleaned_data.get("DELETE")]
            entries = [(row["account"].code, row["amount"] if row["side"] == "debit" else -row["amount"]) for row in rows]
            try:
                journal = services.manual_journal(entries=entries, user=request.user, **form.cleaned_data)
            except InventoryError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"{journal.number} 已入帳。")
                return redirect("finance:journal-detail", pk=journal.pk)
    return render(request, "inventory/multi_form.html", {
        "active": "finance", "title": "新增手動傳票", "line_title": "借貸分錄",
        "form": form, "lines": lines, "back": reverse("finance:journals"), "submit": "確認入帳",
    })


@finance_access
def journal_reverse(request, pk):
    require(request, "post_manual_journal")
    journal = get_object_or_404(Journal, pk=pk)
    form = forms.ReverseForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            reversal = services.reverse_manual(journal=journal, user=request.user, **form.cleaned_data)
        except InventoryError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{reversal.number} 沖銷 {journal.number}。")
            return redirect("finance:journal-detail", pk=reversal.pk)
    return editor(request, form, "沖銷傳票", reverse("finance:journal-detail", args=[pk]), subtitle=journal.number)


def export_csv(name, columns, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, quoting=csv.QUOTE_ALL)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([
            "'" + item if isinstance(item, str) and item.lstrip().startswith(("=", "+", "-", "@")) else item
            for item in row
        ])
    return response


@finance_access
def trial_balance(request):
    form, start, end = period(request)
    end = end or timezone.localdate()
    in_period = Q(journalline__journal__booked_on__lte=end)
    opening = Q(pk__isnull=True)
    if start:
        in_period &= Q(journalline__journal__booked_on__gte=start)
        opening = Q(journalline__journal__booked_on__lt=start)
    accounts = Account.objects.annotate(
        opening_debit=Sum("journalline__debit", filter=opening, default=0),
        opening_credit=Sum("journalline__credit", filter=opening, default=0),
        debit=Sum("journalline__debit", filter=in_period, default=0),
        credit=Sum("journalline__credit", filter=in_period, default=0),
    ).order_by("code")
    rows = []
    for account in accounts:
        beginning = account.opening_debit - account.opening_credit
        ending = beginning + account.debit - account.credit
        rows.append((account.code, account.name, beginning, account.debit, account.credit, ending))
    totals = [sum(row[index] for row in rows) for index in range(2, 6)]
    columns = ["科目代碼", "科目名稱", "期初淨額", "本期借方", "本期貸方", "期末淨額"]
    if request.GET.get("format") == "csv" and not form.errors:
        return export_csv("trial-balance", columns, [*rows, ("", "合計", *totals)])
    return render(request, "finance/trial_balance.html", {
        "active": "finance", "form": form, "rows": rows, "columns": columns, "totals": totals,
        "balanced": totals[1] == totals[2] and totals[3] == 0, "end": end,
    })


@finance_access
def aging(request):
    form = forms.AgingForm(request.GET or None)
    values = form.cleaned_data if form.is_valid() else {}
    as_of = values.get("as_of") or timezone.localdate()
    kind = values.get("kind") or Order.Kind.SALE
    invoices = Invoice.objects.filter(order__kind=kind, issued_on__lte=as_of).select_related("order", "partner")
    invoices = invoices.prefetch_related(
        Prefetch("payments", queryset=Payment.objects.filter(paid_on__lte=as_of)),
        Prefetch("credit_applications", queryset=CreditApplication.objects.filter(applied_on__lte=as_of)),
        Prefetch("applied_credits", queryset=CreditApplication.objects.filter(applied_on__lte=as_of)),
    )
    buckets = ["未到期", "1–30 天", "31–60 天", "61–90 天", "90 天以上"]
    rows = []
    totals = [services.ZERO for _ in buckets]
    for invoice in invoices:
        settlement = sum(
            item.amount for relation in (invoice.payments, invoice.credit_applications, invoice.applied_credits)
            for item in relation.all()
        )
        amount = invoice.total - settlement
        if not amount:
            continue
        if invoice.kind == Invoice.Kind.CREDIT:
            amount = -amount
        days = (as_of - invoice.due_on).days
        bucket = 0 if days <= 0 else min((days - 1) // 30 + 1, 4)
        totals[bucket] += amount
        rows.append((invoice, buckets[bucket], amount))
    if request.GET.get("format") == "csv" and not form.errors:
        export_rows = [(invoice.number, invoice.partner.name, invoice.due_on, bucket, amount)
                       for invoice, bucket, amount in rows]
        return export_csv("aging", ["單號", "往來對象", "到期日", "帳齡", "餘額"], export_rows)
    return render(request, "finance/aging.html", {
        "active": "finance", "form": form, "rows": rows, "buckets": list(zip(buckets, totals)),
        "as_of": as_of, "kind": kind, "total": sum(totals, services.ZERO),
    })


@finance_access
def statements(request):
    form, start, end = period(request)
    end = end or timezone.localdate()
    cutoff = Q(journalline__journal__booked_on__lte=end)
    window = cutoff
    if start:
        window &= Q(journalline__journal__booked_on__gte=start)
    accounts = Account.objects.annotate(
        as_of_debit=Sum("journalline__debit", filter=cutoff, default=0),
        as_of_credit=Sum("journalline__credit", filter=cutoff, default=0),
        period_debit=Sum("journalline__debit", filter=window, default=0),
        period_credit=Sum("journalline__credit", filter=window, default=0),
    ).order_by("code")
    income_rows, position_rows = [], []
    profit = retained = assets = liabilities = equity = services.ZERO
    for account in accounts:
        position = account.as_of_debit - account.as_of_credit
        if account.kind in (Account.Kind.REVENUE, Account.Kind.EXPENSE):
            performance = account.period_credit - account.period_debit
            income_rows.append((account, performance))
            profit += performance
            retained -= position
        else:
            if account.kind == Account.Kind.ASSET:
                assets += position
            elif account.kind == Account.Kind.LIABILITY:
                position = -position
                liabilities += position
            else:
                position = -position
                equity += position
            position_rows.append((account, position))
    return render(request, "finance/statements.html", {
        "active": "finance", "form": form, "start": start, "end": end,
        "income_rows": income_rows, "position_rows": position_rows, "profit": profit,
        "retained": retained, "assets": assets, "liabilities": liabilities, "equity": equity + retained,
        "balanced": assets == liabilities + equity + retained,
    })
