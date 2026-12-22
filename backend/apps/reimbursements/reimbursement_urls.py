from django.urls import re_path
from .views import (
    ReimbursementListCreateView,
    ReimbursementExportView,
    ReimbursementPaidEarlierView,
    ReimbursementUploadUrlView,
    ReimbursementUploadProxyView,
    ReimbursementApprovalsView,
    ReimbursementBulkTemplateView,
    ReimbursementBulkUploadView,
    ReimbursementDetailView,
    ReimbursementApproveView,
    ReimbursementRejectView,
    ReimbursementDocumentUrlView,
    ReimbursementCombinedDocumentsView,
)

urlpatterns = [
    re_path(r'^export/?$', ReimbursementExportView.as_view(), name='reimbursement_export'),
    re_path(r'^paid-earlier/?$', ReimbursementPaidEarlierView.as_view(), name='reimbursement_paid_earlier'),
    re_path(r'^upload-url/?$', ReimbursementUploadUrlView.as_view(), name='reimbursement_upload_url'),
    re_path(r'^upload-proxy/?$', ReimbursementUploadProxyView.as_view(), name='reimbursement_upload_proxy'),
    re_path(r'^approvals/?$', ReimbursementApprovalsView.as_view(), name='reimbursement_approvals'),
    re_path(r'^bulk/template/?$', ReimbursementBulkTemplateView.as_view(), name='reimbursement_bulk_template'),
    re_path(r'^bulk/?$', ReimbursementBulkUploadView.as_view(), name='reimbursement_bulk_upload'),
    re_path(
        r'^(?P<claim_id>[^/]+)/documents/combined/?$',
        ReimbursementCombinedDocumentsView.as_view(),
        name='reimbursement_documents_combined',
    ),
    re_path(
        r'^(?P<claim_id>[^/]+)/documents/(?P<kind>[^/]+)/(?P<index>\d+)/?$',
        ReimbursementDocumentUrlView.as_view(),
        name='reimbursement_document_url',
    ),
    re_path(r'^(?P<claim_id>[^/]+)/approve/?$', ReimbursementApproveView.as_view(), name='reimbursement_approve'),
    re_path(r'^(?P<claim_id>[^/]+)/reject/?$', ReimbursementRejectView.as_view(), name='reimbursement_reject'),
    re_path(r'^(?P<claim_id>[^/]+)/?$', ReimbursementDetailView.as_view(), name='reimbursement_detail'),
    re_path(r'^$', ReimbursementListCreateView.as_view(), name='reimbursement_list_create'),
]
