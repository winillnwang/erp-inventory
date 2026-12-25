from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.response import Response

from inventory.api import InventoryViewSet, perform_operation, require_permission

from . import services
from .models import BOM, BOMLine, ProductionBatch, WorkOrder


class MaterialSerializer(serializers.ModelSerializer):
    class Meta:
        model = BOMLine
        fields = ("material", "per_unit")


class BOMSerializer(serializers.ModelSerializer):
    lines = MaterialSerializer(many=True, min_length=1, max_length=50)
    note = serializers.CharField(max_length=300, allow_blank=True, default="")

    class Meta:
        model = BOM
        fields = ("id", "product", "version", "note", "active", "lines")
        read_only_fields = ("active",)


class WorkOrderSerializer(serializers.ModelSerializer):
    number = serializers.CharField(read_only=True)
    note = serializers.CharField(max_length=300, allow_blank=True, default="")
    materials = MaterialSerializer(many=True, read_only=True)

    class Meta:
        model = WorkOrder
        fields = ("id", "number", "bom", "warehouse", "planned", "produced", "due_on", "status", "note", "materials")
        read_only_fields = ("produced", "status")


class WorkChangeSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=("release", "cancel"))
    note = serializers.CharField(max_length=300, allow_blank=True, default="")


class BatchInputSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=2_147_483_647)
    note = serializers.CharField(max_length=300, allow_blank=True, default="")


class BatchSerializer(serializers.ModelSerializer):
    number = serializers.CharField(read_only=True)

    class Meta:
        model = ProductionBatch
        fields = ("id", "number", "order", "quantity", "note", "created_at", "created_by")


class BOMViewSet(mixins.CreateModelMixin, InventoryViewSet):
    queryset = BOM.objects.prefetch_related("lines")
    serializer_class = BOMSerializer

    def create(self, request, *args, **kwargs):
        require_permission(request.user, "manufacturing.add_bom")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        bom = perform_operation(services.create_bom, user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(bom).data, status=status.HTTP_201_CREATED)


class WorkOrderViewSet(mixins.CreateModelMixin, InventoryViewSet):
    queryset = WorkOrder.objects.prefetch_related("materials")
    serializer_class = WorkOrderSerializer

    def create(self, request, *args, **kwargs):
        require_permission(request.user, "manufacturing.add_workorder")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = perform_operation(services.create_work_order, user=request.user, **serializer.validated_data)
        return Response(self.get_serializer(order).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=WorkChangeSerializer, responses={200: WorkOrderSerializer})
    @action(detail=True, methods=["post"])
    def change(self, request, pk=None):
        require_permission(request.user, "manufacturing.release_workorder")
        serializer = WorkChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = perform_operation(
            services.change_work_order, order=self.get_object(), user=request.user, **serializer.validated_data
        )
        return Response(self.get_serializer(order).data)

    @extend_schema(request=BatchInputSerializer, responses={201: BatchSerializer})
    @action(detail=True, methods=["post"])
    def production(self, request, pk=None):
        require_permission(request.user, "manufacturing.post_production")
        serializer = BatchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        batch = perform_operation(
            services.complete_batch, order=self.get_object(), user=request.user, **serializer.validated_data
        )
        return Response(BatchSerializer(batch).data, status=status.HTTP_201_CREATED)


class BatchViewSet(InventoryViewSet):
    queryset = ProductionBatch.objects.all()
    serializer_class = BatchSerializer
