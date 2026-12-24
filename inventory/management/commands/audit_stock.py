from django.core.management.base import BaseCommand, CommandError
from django.db.models import F, Sum

from inventory.models import StockBalance


class Command(BaseCommand):
    help = "Check that every stock balance equals the sum of its ledger movements."

    def handle(self, *args, **options):
        mismatches = list(
            StockBalance.objects.annotate(ledger_total=Sum("movements__delta", default=0))
            .exclude(quantity=F("ledger_total"))
            .values("product__sku", "warehouse__name", "quantity", "ledger_total")
        )
        if mismatches:
            for row in mismatches:
                self.stderr.write(
                    f"{row['product__sku']} · {row['warehouse__name']}: "
                    f"庫存 {row['quantity']}，異動合計 {row['ledger_total']}"
                )
            raise CommandError(f"有 {len(mismatches)} 筆庫存餘額不符。")
        self.stdout.write(self.style.SUCCESS("庫存餘額與異動合計一致。"))
