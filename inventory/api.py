from django.db import IntegrityError
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from . import serializers, services
from .models import Movement, Order, Partner, Product, StockBalance, Transfer, Warehouse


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
    except DjangoPermissionDenied as error:
        raise PermissionDenied() from error


class InventoryViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [InventoryPermission]
    pagination_class = InventoryPagination


class MasterViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, InventoryViewSet):
    immutable_fields = ()

    def perform_create(self, serializer):
        model = self.get_queryset().model
        require_permission(self.request.user, f"inventory.add_{model._meta.model_name}")
        self.save_master(serializer)

    def perform_update(self, serializer):
        instance = serializer.instance
        require_permission(self.request.user, f"inventory.change_{instance._meta.model_name}")
        for field in self.immutable_fields:
            if field in serializer.validated_data and serializer.validated_data[field] != getattr(instance, field):
                raise ValidationError({field: "建檔後不可變更此欄位。"})
        self.save_master(serializer)

    def save_master(self, serializer):
        try:
            serializer.save()
        except IntegrityError as error:
            raise ValidationError({"detail": "資料與現有紀錄重複。"}) from error


class ProductViewSet(MasterViewSet):
    immutable_fields = ("sku", "unit", "standard_cost", "kind")
    queryset = Product.objects.all()
    serializer_class = serializers.ProductSerializer


class PartnerViewSet(MasterViewSet):
    immutable_fields = ("kind",)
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

    @extend_schema(request=serializers.OrderDraftSerializer, responses={200: serializers.OrderSerializer})
    @action(detail=True, methods=["put"])
    def draft(self, request, pk=None):
        serializer = serializers.OrderDraftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = perform_operation(services.edit_order, order=self.get_object(), user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(order).data)

    @extend_schema(request=serializers.OrderReviewSerializer, responses={200: serializers.OrderSerializer})
    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        serializer = serializers.OrderReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = perform_operation(services.review_order, order=self.get_object(), user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(order).data)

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


    @extend_schema(request=serializers.OrderCloseSerializer, responses={200: serializers.OrderSerializer})
    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        order = self.get_object()
        require_permission(request.user, services.create_permission(order.kind))
        serializer = serializers.OrderCloseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        closed = perform_operation(services.close_order, order=order, user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(closed).data)


class TransferViewSet(mixins.CreateModelMixin, InventoryViewSet):
    queryset = Transfer.objects.all()
    serializer_class = serializers.TransferSerializer

    def create(self, request, *args, **kwargs):
        require_permission(request.user, "inventory.add_transfer")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        transfer = perform_operation(services.transfer_stock, user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(transfer).data, status=status.HTTP_201_CREATED)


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
