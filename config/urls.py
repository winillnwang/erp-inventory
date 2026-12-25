from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from finance import api as finance_api
from inventory import api, views
from manufacturing import api as manufacturing_api

router = DefaultRouter()
router.register("products", api.ProductViewSet)
router.register("partners", api.PartnerViewSet)
router.register("warehouses", api.WarehouseViewSet)
router.register("orders", api.OrderViewSet)
router.register("balances", api.BalanceViewSet)
router.register("movements", api.MovementViewSet)
router.register("transfers", api.TransferViewSet)
router.register("invoices", finance_api.InvoiceViewSet)
router.register("journals", finance_api.JournalViewSet)
router.register("boms", manufacturing_api.BOMViewSet)
router.register("work-orders", manufacturing_api.WorkOrderViewSet)
router.register("production-batches", manufacturing_api.BatchViewSet)

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("manage/", admin.site.urls),
    path("finance/", include("finance.urls")),
    path("manufacturing/", include("manufacturing.urls")),
    path("orders/list/<str:kind>/", views.order_list, name="order-list"),
    path("orders/new/<str:kind>/", views.order_create, name="order-create"),
    path("orders/<int:pk>/", views.order_detail, name="order-detail"),
    path("orders/<int:pk>/edit/", views.order_edit, name="order-edit-form"),
    path("orders/<int:pk>/review/<str:action>/", views.order_review, name="order-review-form"),
    path("orders/<int:pk>/post/<str:mode>/", views.order_posting, name="order-post-form"),
    path("orders/<int:pk>/close/", views.order_close, name="order-close-form"),
    path("stock/", views.stock_list, name="stock-list"),
    path("stock/transfers/", views.transfer_list, name="transfer-list"),
    path("stock/transfers/new/", views.transfer_create, name="transfer-create"),
    path("stock/transfers/<int:pk>/", views.transfer_detail, name="transfer-detail"),
    path("stock/movements/", views.movement_list, name="movement-list"),
    path("stock/entry/<int:product_id>/<int:warehouse_id>/", views.stock_entry, name="stock-entry"),
    path("master/<str:section>/", views.master_list, name="master-list"),
    path("master/<str:section>/new/", views.master_create, name="master-create"),
    path("master/<str:section>/<int:pk>/edit/", views.master_edit, name="master-edit"),
    path("api/token/", TokenObtainPairView.as_view(), name="token-obtain"),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs"),
    path("api/", include(router.urls)),
]
