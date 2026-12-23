from django.urls import re_path
from .views import (
    NetInfraBillingAuthView,
    NetInfraBillingAuthStatusView,
    BillingLocationsHierarchyView,
    BillingLocationMasterView,
    BillingLocationSnapshotByBlockView,
    BillingCatalogView,
    BillingGstStatesView,
    BillingItemCategoriesView,
    BillingMasterListCreateView,
    BillingMasterDetailView,
    BillingMasterToggleStatusView,
    BillingBankAccountSetDefaultView,
)

urlpatterns = [
    re_path(r'^auth/login/?$', NetInfraBillingAuthView.as_view(), name='billing_auth_login'),
    re_path(r'^auth/status/?$', NetInfraBillingAuthStatusView.as_view(), name='billing_auth_status'),
    re_path(r'^locations/hierarchy/?$', BillingLocationsHierarchyView.as_view(), name='billing_locations_hierarchy'),
    re_path(r'^locations/master/?$', BillingLocationMasterView.as_view(), name='billing_locations_master'),
    re_path(
        r'^locations/snapshot/(?P<block_id>[^/]+)/?$',
        BillingLocationSnapshotByBlockView.as_view(),
        name='billing_locations_snapshot_by_block',
    ),
    re_path(r'^reimbursement/catalog/?$', BillingCatalogView.as_view(), name='billing_reimbursement_catalog'),
    re_path(r'^views/gst-states/?$', BillingGstStatesView.as_view(), name='billing_views_gst_states'),
    re_path(r'^views/item-categories/?$', BillingItemCategoriesView.as_view(), name='billing_views_item_categories'),
    re_path(
        r'^masters/bank-accounts/(?P<master_id>[^/]+)/actions/set-default/?$',
        BillingBankAccountSetDefaultView.as_view(),
        name='billing_bank_account_set_default',
    ),
    re_path(
        r'^masters/(?P<slug>[^/]+)/(?P<master_id>[^/]+)/(?P<action_name>activate|deactivate)/?$',
        BillingMasterToggleStatusView.as_view(),
        name='billing_master_toggle_status',
    ),
    re_path(
        r'^masters/(?P<slug>[^/]+)/(?P<master_id>[^/]+)/?$',
        BillingMasterDetailView.as_view(),
        name='billing_master_detail',
    ),
    re_path(
        r'^masters/(?P<slug>[^/]+)/?$',
        BillingMasterListCreateView.as_view(),
        name='billing_master_list_create',
    ),
]
