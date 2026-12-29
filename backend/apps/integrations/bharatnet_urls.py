from django.urls import re_path
from .bharatnet_views import BharatNetTDMonitoringView, BharatNetLiveViewAPIView

urlpatterns = [
    re_path(r'^td-monitoring/?$', BharatNetTDMonitoringView.as_view(), name='bharatnet_td_monitoring'),
    re_path(r'^live-view/(?P<token>[^/]+)/?$', BharatNetLiveViewAPIView.as_view(), name='bharatnet_live_view_api'),
]
