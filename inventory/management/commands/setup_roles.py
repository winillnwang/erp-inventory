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
            "倉管人員": ["post_order", "adjust_stock", "add_transfer"],
            "唯讀查詢": [],
        }
        for role, codenames in roles.items():
            group, _ = Group.objects.get_or_create(name=role)
            permissions = Permission.objects.filter(
                content_type__app_label="inventory", codename__in=["view_product", *codenames]
            )
            group.permissions.set(permissions)
            self.stdout.write(f"{role} 權限已設定")
