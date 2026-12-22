from django.urls import re_path
from .views import (
    InvoiceListCreateView,
    InvoiceClaimsView,
    InvoiceDetailView,
    InvoiceSubmitView,
)

urlpatterns = [
    re_path(r'^claims/?$', InvoiceClaimsView.as_view(), name='invoice_claims'),
    re_path(r'^(?P<invoice_id>[^/]+)/submit/?$', InvoiceSubmitView.as_view(), name='invoice_submit'),
    re_path(r'^(?P<invoice_id>[^/]+)/?$', InvoiceDetailView.as_view(), name='invoice_detail'),
    re_path(r'^$', InvoiceListCreateView.as_view(), name='invoice_list_create'),
]
