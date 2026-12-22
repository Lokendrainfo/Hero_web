from django.urls import path, re_path
from .views import (
    PlannerDetailView,
    PlannerMapLayersView,
    PlannerListView,
    PlannerMultiMapLayersView,
    BoqPlannerListView,
    BoqPlannerDetailView,
    BoqPlannerMapLayersView,
    BoqPlannerMultiMapLayersView,
)

urlpatterns = [
    re_path(r'^boq/plans/?$', BoqPlannerListView.as_view(), name='boq_planner_list'),
    re_path(r'^boq/multi-map-layers/?$', BoqPlannerMultiMapLayersView.as_view(), name='boq_planner_multi_map_layers'),
    re_path(r'^boq/(?P<boq_id>[^/]+)/map-layers/?$', BoqPlannerMapLayersView.as_view(), name='boq_planner_map_layers'),
    re_path(r'^boq/(?P<boq_id>[^/]+)/?$', BoqPlannerDetailView.as_view(), name='boq_planner_detail'),
    path('plans/', PlannerListView.as_view(), name='planner_list'),
    path('plans', PlannerListView.as_view(), name='planner_list_alias'),
    path('multi-map-layers/', PlannerMultiMapLayersView.as_view(), name='planner_multi_map_layers'),
    path('multi-map-layers', PlannerMultiMapLayersView.as_view(), name='planner_multi_map_layers_alias'),
    path('<str:plan_id>/map-layers/', PlannerMapLayersView.as_view(), name='planner_map_layers'),
    path('<str:plan_id>/map-layers', PlannerMapLayersView.as_view(), name='planner_map_layers_alias'),
    path('<str:plan_id>/', PlannerDetailView.as_view(), name='planner_detail'),
    path('<str:plan_id>', PlannerDetailView.as_view(), name='planner_detail_alias'),
]
