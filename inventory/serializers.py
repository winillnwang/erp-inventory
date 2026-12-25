from rest_framework import serializers

from .models import Movement, Order, OrderLine, Partner, Product, StockBalance, Transfer, Warehouse


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ("id", "sku", "name", "kind", "unit", "minimum", "standard_cost")

    def validate_sku(self, value):
        duplicates = Product.objects.filter(sku__iexact=value)
        if self.instance:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError("商品編號已存在。")
        return value


class PartnerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Partner
        fields = ("id", "kind", "name", "contact")

    def validate(self, attrs):
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        name = attrs.get("name", getattr(self.instance, "name", None))
        duplicates = Partner.objects.filter(kind=kind, name__iexact=name)
        if self.instance:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError("同類型的往來對象名稱已存在。")
        return attrs


class WarehouseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Warehouse
        fields = ("id", "name")

    def validate_name(self, value):
        duplicates = Warehouse.objects.filter(name__iexact=value)
        if self.instance:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError("倉庫名稱已存在。")
        return value


class OrderLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderLine
        fields = ("id", "product", "quantity", "unit_price", "fulfilled", "returned")
        read_only_fields = ("id", "fulfilled", "returned")


class OrderSerializer(serializers.ModelSerializer):
    number = serializers.CharField(read_only=True)
    lines = OrderLineSerializer(many=True, allow_empty=False, max_length=50)
    note = serializers.CharField(max_length=300, allow_blank=True, default="")

    class Meta:
        model = Order
        fields = (
            "id", "number", "kind", "partner", "warehouse", "note", "review", "version", "created_at",
            "created_by", "closed_at", "closed_by", "close_note", "lines",
        )
        read_only_fields = ("id", "review", "version", "created_at", "created_by", "closed_at", "closed_by", "close_note")


class OrderDraftSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    partner = serializers.PrimaryKeyRelatedField(queryset=Partner.objects.all())
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.all())
    note = serializers.CharField(max_length=300, allow_blank=True, default="")
    lines = OrderLineSerializer(many=True, allow_empty=False, max_length=50)


class OrderReviewSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=("submit", "approve", "return", "void"))
    version = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=300, allow_blank=True, default="")


class PostingLineSerializer(serializers.Serializer):
    line = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=2_147_483_647)


class PostingSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=("fulfill", "return"))
    lines = PostingLineSerializer(many=True, allow_empty=False, max_length=50)
    note = serializers.CharField(max_length=300, allow_blank=True, default="")

    def validate_lines(self, rows):
        quantities = {row["line"]: row["quantity"] for row in rows}
        if len(quantities) != len(rows):
            raise serializers.ValidationError("過帳明細不可重複。")
        return quantities


class OrderCloseSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=300)


class TransferSerializer(serializers.ModelSerializer):
    number = serializers.CharField(read_only=True)

    class Meta:
        model = Transfer
        fields = (
            "id", "number", "product", "source", "destination", "quantity", "note",
            "created_at", "created_by",
        )
        read_only_fields = ("id", "number", "created_at", "created_by")


class StockEntrySerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.all())
    kind = serializers.ChoiceField(choices=(Movement.Kind.OPENING, Movement.Kind.ADJUSTMENT))
    expected = serializers.IntegerField(min_value=0, max_value=9_223_372_036_854_775_807)
    counted = serializers.IntegerField(min_value=0, max_value=9_223_372_036_854_775_807)
    note = serializers.CharField(max_length=300)


class BalanceSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockBalance
        fields = ("id", "product", "warehouse", "quantity")


class MovementSerializer(serializers.ModelSerializer):
    product = serializers.IntegerField(source="balance.product_id")
    warehouse = serializers.IntegerField(source="balance.warehouse_id")
    order = serializers.IntegerField(source="line.order_id", default=None)

    class Meta:
        model = Movement
        fields = (
            "id", "kind", "product", "warehouse", "order", "line", "transfer", "batch", "delta", "unit_cost", "resulting_quantity",
            "note", "created_by", "created_at",
        )
