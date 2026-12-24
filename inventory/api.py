from django.db import IntegrityError
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from . import serializers, services
from .models import Movement, Order, Partner, Product, StockBalance, Warehouse


class InventoryPermission(BasePermission):
    def has_permission(self, request, view):
        return request.user.has_perm("inventory.view_product")


class InventoryPagination(PageNumberPagination):
    page_size = 50


def require_permission(user, permission):
    if not user.has_perm(permission):
        raise PermissionDenied()


def perform_operation(operation, **kwargs):
    try:
        return operation(**kwargs)
    except services.InventoryError as error:
        raise ValidationError({"detail": str(error)}) from error


class InventoryViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [InventoryPermission]
    pagination_class = InventoryPagination


class MasterViewSet(mixins.CreateModelMixin, InventoryViewSet):
    def perform_create(self, serializer):
        model = self.get_queryset().model
        require_permission(self.request.user, f"inventory.add_{model._meta.model_name}")
        try:
            serializer.save()
        except IntegrityError as error:
            raise ValidationError({"detail": "資料與現有紀錄重複。"}) from error


class ProductViewSet(MasterViewSet):
    queryset = Product.objects.all()
    serializer_class = serializers.ProductSerializer


class PartnerViewSet(MasterViewSet):
    queryset = Partner.objects.all()
    serializer_class = serializers.PartnerSerializer


class WarehouseViewSet(MasterViewSet):
    queryset = Warehouse.objects.all()
    serializer_class = serializers.WarehouseSerializer


class OrderViewSet(mixins.CreateModelMixin, InventoryViewSet):
    queryset = Order.objects.prefetch_related("lines")
    serializer_class = serializers.OrderSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        require_permission(request.user, services.create_permission(serializer.validated_data["kind"]))
        order = perform_operation(services.create_order, user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(order).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=serializers.PostingSerializer,
        responses={201: serializers.MovementSerializer(many=True)},
    )
    @action(detail=True, methods=["post"])
    def posting(self, request, pk=None):
        require_permission(request.user, "inventory.post_order")
        serializer = serializers.PostingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        movements = perform_operation(
            services.post_order, order=self.get_object(), user=request.user,
            mode=values["mode"], quantities=values["lines"], note=values["note"],
        )
        return Response(serializers.MovementSerializer(movements, many=True).data, status=status.HTTP_201_CREATED)


class BalanceViewSet(InventoryViewSet):
    queryset = StockBalance.objects.order_by("product_id", "warehouse_id")
    serializer_class = serializers.BalanceSerializer


class MovementViewSet(InventoryViewSet):
    queryset = Movement.objects.select_related("balance", "line")
    serializer_class = serializers.MovementSerializer

    @extend_schema(
        request=serializers.StockEntrySerializer,
        responses={201: serializers.MovementSerializer},
    )
    @action(detail=False, methods=["post"], url_path="stock-entry")
    def stock_entry(self, request):
        require_permission(request.user, "inventory.adjust_stock")
        serializer = serializers.StockEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        movement = perform_operation(services.enter_stock, user=request.user, **serializer.validated_data)
        return Response(serializers.MovementSerializer(movement).data, status=status.HTTP_201_CREATED)
