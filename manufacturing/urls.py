from django.urls import path

from . import views

app_name = "mfg"
urlpatterns = [
    path("", views.work_list, name="work-orders"),
    path("boms/", views.bom_list, name="boms"),
    path("boms/new/", views.bom_create, name="bom-create"),
    path("boms/<int:pk>/", views.bom_detail, name="bom-detail"),
    path("work/new/", views.work_create, name="work-create"),
    path("work/<int:pk>/", views.work_detail, name="work-detail"),
    path("work/<int:pk>/production/", views.batch_create, name="batch-create"),
    path("work/<int:pk>/<str:action>/", views.work_action, name="work-action"),
    path("batches/<int:pk>/", views.batch_detail, name="batch-detail"),
]
