from collections import defaultdict

from django.core.management.base import BaseCommand, CommandError
from django.db.models import F, Sum

from finance.models import Invoice, Journal, JournalLine
from finance.services import STOCK_ACCOUNTS, ZERO
from inventory.models import Movement, Order, StockBalance


class Command(BaseCommand):
    help = "Reconcile journals, inventory, receivables, payables, and received-not-invoiced."

    def handle(self, *args, **options):
        mismatches = list(
            Journal.objects.annotate(debit=Sum("lines__debit", default=0), credit=Sum("lines__credit", default=0))
            .exclude(debit=F("credit")).values_list("id", flat=True)
        )
        empty = Journal.objects.filter(lines__isnull=True).values_list("id", flat=True)
        problems = [f"傳票 #{pk} 借貸不平衡或無分錄" for pk in [*mismatches, *empty]]
        ledger = defaultdict(lambda: ZERO)
        for group in JournalLine.objects.values("account__code").annotate(
            debit=Sum("debit"), credit=Sum("credit")
        ):
            ledger[group["account__code"]] = group["debit"] - group["credit"]

        expected = defaultdict(lambda: ZERO)
        for balance in StockBalance.objects.select_related("product"):
            expected[STOCK_ACCOUNTS[balance.product.kind]] += balance.quantity * balance.product.standard_cost

        for invoice in Invoice.objects.select_related("order"):
            signed = invoice.outstanding if invoice.kind == Invoice.Kind.CHARGE else -invoice.outstanding
            if invoice.order.kind == Order.Kind.SALE:
                expected["1200"] += signed
            else:
                expected["2100"] -= signed
                expected["2150"] += invoice.total if invoice.kind == Invoice.Kind.CHARGE else -invoice.total

        receipts = Movement.objects.filter(
            kind__in=[Movement.Kind.RECEIPT, Movement.Kind.PURCHASE_RETURN], unit_cost__gt=0
        ).select_related("line")
        expected["2150"] -= sum((move.delta * move.line.unit_price for move in receipts), ZERO)
        for code in sorted({"1200", "2100", "2150", *STOCK_ACCOUNTS.values()}):
            if ledger[code] != expected[code]:
                problems.append(f"{code} 總帳 {ledger[code]:,.2f}，來源明細 {expected[code]:,.2f}")
        if problems:
            for problem in problems:
                self.stderr.write(problem)
            raise CommandError("財務對帳發現差異。")
        self.stdout.write(self.style.SUCCESS("傳票借貸及存貨、應收、應付、暫估應付控制科目一致。"))
