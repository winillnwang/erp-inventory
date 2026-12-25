from django.db import migrations


def seed_chart(apps, schema_editor):
    account = apps.get_model("finance", "Account")
    accounts = {
        "1100": ("銀行存款", "asset"),
        "1200": ("應收帳款", "asset"),
        "1300": ("商品存貨", "asset"),
        "1310": ("原料存貨", "asset"),
        "1320": ("成品存貨", "asset"),
        "2100": ("應付帳款", "liability"),
        "2150": ("暫估應付", "liability"),
        "3100": ("期初權益", "equity"),
        "4100": ("銷貨收入", "revenue"),
        "5100": ("銷貨成本", "expense"),
        "5200": ("採購價差", "expense"),
        "5300": ("盤點損益", "expense"),
        "5400": ("製造差異", "expense"),
    }
    for code, (name, kind) in accounts.items():
        account.objects.using(schema_editor.connection.alias).get_or_create(
            code=code, defaults={"name": name, "kind": kind},
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0001_initial")]
    operations = [migrations.RunPython(seed_chart, migrations.RunPython.noop)]
