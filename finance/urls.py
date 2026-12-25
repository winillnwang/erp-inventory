from django.urls import path

from . import views

app_name = "finance"
urlpatterns = [
    path("", views.trial_balance, name="trial-balance"),
    path("aging/", views.aging, name="aging"),
    path("statements/", views.statements, name="statements"),
    path("invoices/", views.invoice_list, name="invoices"),
    path("invoices/order/<int:pk>/new/", views.invoice_create, name="invoice-create"),
    path("invoices/<int:pk>/", views.invoice_detail, name="invoice-detail"),
    path("invoices/<int:pk>/pay/", views.payment_create, name="payment-create"),
    path("invoices/<int:pk>/apply/", views.credit_apply, name="credit-apply"),
    path("journals/", views.journals, name="journals"),
    path("journals/new/", views.journal_create, name="journal-create"),
    path("journals/<int:pk>/", views.journal_detail, name="journal-detail"),
    path("journals/<int:pk>/reverse/", views.journal_reverse, name="journal-reverse"),
]
