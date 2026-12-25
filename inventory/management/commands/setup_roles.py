from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction


class Command(BaseCommand):
    help = "Initialize ERP permission groups after migrating."

    @transaction.atomic
    def handle(self, *args, **options):
        roles = {
            "主檔管理": [
                "add_product", "add_partner", "add_warehouse",
                "change_product", "change_partner", "change_warehouse",
            ],
            "採購人員": ["create_purchase_order"],
            "業務人員": ["create_sale_order"],
            "簽核主管": ["review_order"],
            "倉管人員": ["post_order", "adjust_stock", "add_transfer"],
            "財會人員": [
                "view_account", "add_invoice", "add_payment", "add_creditapplication", "post_manual_journal",
            ],
            "生管人員": ["add_bom", "add_workorder", "release_workorder"],
            "製造人員": ["post_production"],
            "唯讀查詢": [],
        }
        for role, codenames in roles.items():
            group, _ = Group.objects.get_or_create(name=role)
            permissions = Permission.objects.filter(
                content_type__app_label__in=["inventory", "finance", "manufacturing"],
                codename__in=["view_product", *codenames]
            )
            group.permissions.set(permissions)
            self.stdout.write(f"{role} 權限已設定")
