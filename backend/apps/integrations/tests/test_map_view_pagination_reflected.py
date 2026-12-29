from unittest.mock import MagicMock, patch
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.authentication.models import User
from apps.common.task_scope import has_reflected_execution_data
from apps.common.ttl_cache import ttl_delete, shared_ttl_set
from apps.integrations.exceptions import IlyncRateLimitException
from apps.integrations.views import IlyncMapViewExecutionsView, IlyncMyTasksListView


class MapViewPaginationAndReflectedDataTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin_user, _ = User.objects.get_or_create(
            username="map_view_pagination_admin",
            defaults={"is_superuser": True, "email": "map_pag_admin@hero.in"},
        )
        self.admin_user.is_superuser = True
        self.admin_user.save()

    def tearDown(self):
        ttl_delete("task_exec:seg-reflected-1")
        ttl_delete("task_exec:seg-unstarted-2")
        ttl_delete(f"map_view_exec_fb:{self.admin_user.id}:0:10")
        ttl_delete(f"map_view_exec_fb:{self.admin_user.id}:latest")

    def test_has_reflected_execution_data_filters_unstarted_stubs(self):
        unstarted = {
            "id": "stub-1",
            "status": "NOT_STARTED",
            "coveredLengthKm": 0,
            "progressPercentage": 0,
        }
        assigned_empty = {
            "id": "stub-2",
            "status": "ASSIGNED",
            "coveredLengthKm": 0,
            "progressPercentage": 0,
        }
        reflected_covered = {
            "id": "active-1",
            "status": "ASSIGNED",
            "coveredLengthKm": 0.45,
        }
        reflected_status = {
            "id": "active-2",
            "status": "IN_PROGRESS",
            "coveredLengthKm": 0,
        }
        self.assertFalse(has_reflected_execution_data(unstarted, require_explicit_activity=True))
        self.assertFalse(has_reflected_execution_data(assigned_empty, require_explicit_activity=True))
        self.assertTrue(has_reflected_execution_data(reflected_covered, require_explicit_activity=True))
        self.assertTrue(has_reflected_execution_data(reflected_status, require_explicit_activity=True))

    @patch("apps.common.task_scope.get_user_authorized_tasks")
    @patch("apps.integrations.ilync_client.IlyncClient.get_task_execution")
    def test_map_view_uses_10_task_pagination_and_calls_only_reflected_tasks(
        self, mock_get_exec, mock_get_auth_tasks
    ):
        mock_get_auth_tasks.return_value = {
            "results": [
                {
                    "id": "seg-reflected-1",
                    "depth": 2,
                    "status": "IN_PROGRESS",
                    "coveredLengthKm": 0.25,
                    "routeSnapshot": {"level": "SEGMENT"},
                    "locationSnapshot": {"state": "RAJASTHAN", "district": "BARMER", "blockName": "AADEL"},
                    "assigneeSnapshot": {"userId": "u1", "name": "Ramesh"},
                },
                {
                    "id": "seg-unstarted-2",
                    "depth": 2,
                    "status": "NOT_STARTED",
                    "coveredLengthKm": 0,
                    "progressPercentage": 0,
                    "routeSnapshot": {"level": "SEGMENT"},
                    "locationSnapshot": {"state": "RAJASTHAN", "district": "BARMER", "blockName": "AADEL"},
                    "assigneeSnapshot": {"userId": "u2", "name": "Suresh"},
                },
            ],
            "totalElements": 25,
            "totalPages": 3,
            "currentPage": 1,
            "pageSize": 10,
        }
        mock_get_exec.return_value = {
            "success": True,
            "data": {
                "fieldData": {
                    "trenching": {
                        "hddShot": [{"tentativeShotLength": 250}],
                        "trenchingMachineDetails": {"machineId": "M-1", "machineName": "DDW-1"},
                    }
                }
            },
        }

        req = self.factory.get("/api/v1/integrations/tasks/map-view-executions/?page=1&size=50")
        force_authenticate(req, user=self.admin_user)
        res = IlyncMapViewExecutionsView.as_view()(req)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        # Clamped to 10-task pagination even if client requested size=50
        self.assertEqual(mock_get_auth_tasks.call_args.kwargs["page"], 1)
        self.assertEqual(mock_get_auth_tasks.call_args.kwargs["size"], 10)

        # Only reflected task fetched upstream telemetry (stub skipped)
        self.assertEqual(mock_get_exec.call_count, 1)
        self.assertEqual(mock_get_exec.call_args.args[0], "seg-reflected-1")

        payload = res.data.get("data", {})
        self.assertEqual(len(payload.get("results", [])), 1)
        self.assertEqual(payload["results"][0]["id"], "seg-reflected-1")
        self.assertEqual(payload["totalElements"], 25)
        self.assertEqual(payload["totalPages"], 3)
        self.assertEqual(payload["size"], 10)

    @patch("apps.common.task_scope.get_user_authorized_tasks")
    def test_map_view_serves_shared_fallback_cache_on_rate_limit(self, mock_get_auth_tasks):
        from django.test import override_settings
        from apps.common.ttl_cache import shared_ttl_delete

        key = f"map_view_exec_fb:{self.admin_user.id}:0:10::::"
        cached_payload = {
            "results": [{"id": "cached-seg-1", "district": "BARMER"}],
            "total": 1,
            "totalElements": 1,
            "totalPages": 1,
            "page": 0,
            "size": 10,
            "is_live": True,
        }
        with override_settings(ILYNC_SHARED_CACHE_IN_TESTS=True):
            try:
                shared_ttl_set(key, cached_payload, ttl_seconds=300)
                mock_get_auth_tasks.side_effect = IlyncRateLimitException("NetInfra API call limit reached")

                req = self.factory.get("/api/v1/integrations/tasks/map-view-executions/?page=0&size=10")
                force_authenticate(req, user=self.admin_user)
                res = IlyncMapViewExecutionsView.as_view()(req)

                self.assertEqual(res.status_code, status.HTTP_200_OK)
                self.assertEqual(res.data["data"]["results"][0]["id"], "cached-seg-1")
            finally:
                shared_ttl_delete(key)

    @patch("apps.common.task_scope.get_user_authorized_tasks")
    def test_my_tasks_defaults_to_10_task_pagination(self, mock_get_auth_tasks):
        mock_get_auth_tasks.return_value = {"results": [], "totalElements": 0, "totalPages": 0}
        req = self.factory.get("/api/v1/integrations/tasks/my-tasks/")
        force_authenticate(req, user=self.admin_user)
        res = IlyncMyTasksListView.as_view()(req)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(mock_get_auth_tasks.call_args.kwargs["size"], 10)

    @patch("apps.integrations.ilync_client.IlyncClient.get_task_execution")
    @patch("apps.integrations.ilync_client.IlyncClient.get_task_children")
    @patch("apps.integrations.ilync_client.IlyncClient.get_my_tasks")
    def test_task_scope_skips_unstarted_telemetry_and_preserves_pagination(
        self, mock_get_tasks, mock_get_children, mock_get_exec
    ):
        from apps.common.task_scope import get_user_authorized_tasks

        mock_get_tasks.return_value = {
            "success": True,
            "data": {
                "content": [
                    {
                        "id": "root-1",
                        "taskType": "FIBER_TRENCHING_DUCTING_TASK",
                        "depth": 0,
                        "status": "IN_PROGRESS",
                        "coveredLengthKm": 0.5,
                    }
                ],
                "totalElements": 35,
                "totalPages": 4,
                "currentPage": 0,
                "pageSize": 10,
            },
        }
        mock_get_children.return_value = {
            "success": True,
            "data": [
                {
                    "id": "seg-active",
                    "taskType": "FIBER_TRENCHING_DUCTING_TASK",
                    "depth": 2,
                    "status": "IN_PROGRESS",
                    "coveredLengthKm": 0.5,
                    "routeSnapshot": {"level": "SEGMENT"},
                },
                {
                    "id": "seg-unstarted",
                    "taskType": "FIBER_TRENCHING_DUCTING_TASK",
                    "depth": 2,
                    "status": "NOT_STARTED",
                    "coveredLengthKm": 0,
                    "progressPercentage": 0,
                    "routeSnapshot": {"level": "SEGMENT"},
                },
            ],
        }
        mock_get_exec.return_value = {"success": True, "data": {"fieldData": {"trenching": {"hddShot": []}}}}

        scoped = get_user_authorized_tasks(
            user=self.admin_user,
            task_type="FIBER_TRENCHING_DUCTING_TASK",
            expand_hierarchy=True,
            include_telemetry=True,
        )

        # Default page size = 10 forwarded to upstream
        self.assertEqual(mock_get_tasks.call_args.kwargs["size"], 10)
        # Only seg-active requested execution telemetry; seg-unstarted skipped
        self.assertEqual(mock_get_exec.call_count, 1)
        self.assertEqual(mock_get_exec.call_args.args[0], "seg-active")
        # Upstream totalElements & totalPages preserved for 10-task pagination
        self.assertEqual(scoped["totalElements"], 35)
        self.assertEqual(scoped["totalPages"], 4)

    @patch("apps.integrations.ilync_client.IlyncClient.get_survey_photo_urls")
    def test_survey_photo_urls_resolves_on_demand_and_caches(self, mock_get_photo_urls):
        from django.test import override_settings
        from apps.common.ttl_cache import shared_ttl_delete
        from apps.integrations.views import IlyncSurveyPhotoUrlsView

        key = "surveys/test123/depthoMeterImage-1"
        mock_get_photo_urls.return_value = {
            "success": True,
            "data": {key: "https://example-s3.local/signed.jpg"},
        }

        with override_settings(ILYNC_SHARED_CACHE_IN_TESTS=True):
            try:
                req = self.factory.post("/api/v1/integrations/survey/photo-urls/", {"photoKeys": [f"/{key}"]}, format="json")
                force_authenticate(req, user=self.admin_user)
                res = IlyncSurveyPhotoUrlsView.as_view()(req)
                self.assertEqual(res.status_code, status.HTTP_200_OK)
                self.assertEqual(res.data["data"][key], "https://example-s3.local/signed.jpg")
                self.assertEqual(mock_get_photo_urls.call_count, 1)

                # Second preview request hits shared TTL cache without upstream call
                req2 = self.factory.post("/api/v1/integrations/survey/photo-urls/", {"photoKeys": [key]}, format="json")
                force_authenticate(req2, user=self.admin_user)
                res2 = IlyncSurveyPhotoUrlsView.as_view()(req2)
                self.assertEqual(res2.status_code, status.HTTP_200_OK)
                self.assertEqual(res2.data["data"][key], "https://example-s3.local/signed.jpg")
                self.assertEqual(mock_get_photo_urls.call_count, 1)
            finally:
                shared_ttl_delete(f"s3_url:{key}")
                ttl_delete(f"s3_url:{key}")

    @patch("apps.integrations.ilync_client.IlyncClient.get_task_execution")
    @patch("apps.integrations.ilync_client.IlyncClient.get_task_children")
    @patch("apps.integrations.ilync_client.IlyncClient.get_task_by_id")
    def test_task_execution_skips_redundant_detail_and_unstarted_siblings(
        self, mock_get_by_id, mock_get_children, mock_get_exec
    ):
        from apps.integrations.views import IlyncTaskExecutionView

        tid = "6b290c66ff6a27f9ff00test"
        mock_get_by_id.return_value = {
            "success": True,
            "data": {
                "id": tid,
                "taskType": "FIBER_TRENCHING_DUCTING_TASK",
                "parentTaskId": "6b290c66ff6a27f9ffeb2000",
                "assigneeSnapshot": {"userId": "6aed8750ca493f61c7d1fba9", "name": "Raju"},
            },
        }
        mock_get_exec.return_value = {
            "success": True,
            "data": {
                "fieldData": {
                    "trenching": {
                        "hddShot": [{"hddShotSerialNo": "S-1", "hddStartTime": "29-12-2026 09:00:00", "hddEndTime": "29-12-2026 10:00:00", "tentativeShotLength": 100}],
                        "pitDetails": [],
                    }
                }
            },
        }
        mock_get_children.return_value = {
            "success": True,
            "data": [
                {"id": "6b290c66ff6a27f9ffeb2001", "status": "NOT_STARTED", "coveredLengthKm": 0, "assigneeSnapshot": {"userId": "6aed8750ca493f61c7d1fba9"}},
                {"id": "6b290c66ff6a27f9ffeb2002", "status": "IN_PROGRESS", "coveredLengthKm": 0.4, "assigneeSnapshot": {"userId": "other-user-999"}},
            ],
        }

        req = self.factory.get(f"/api/v1/integrations/tasks/{tid}/execution/?userId=6aed8750ca493f61c7d1fba9")
        force_authenticate(req, user=self.admin_user)
        res = IlyncTaskExecutionView.as_view()(req, task_id=tid)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        # Task detail fetched ONCE (not duplicated) and never per-sibling
        self.assertEqual(mock_get_by_id.call_count, 1)
        # Only direct task execution fetched; unstarted stub and other-user sibling skipped
        self.assertEqual(mock_get_exec.call_count, 1)
        self.assertEqual(len(res.data["data"]["fieldData"]["trenching"]["hddShot"]), 1)

    @patch("apps.integrations.ilync_client.IlyncClient.get")
    def test_ilync_client_serves_stale_detail_and_execution_on_rate_limit(self, mock_client_get):
        from django.test import override_settings
        from apps.common.ttl_cache import shared_ttl_delete
        from apps.integrations.ilync_client import IlyncClient

        tid = "6b290c66ff6a27f9ff00test"
        mock_client_get.side_effect = [
            {"success": True, "data": {"id": tid, "taskType": "FIBER_TRENCHING_DUCTING_TASK"}},
            {"success": True, "data": {"fieldData": {"trenching": {"hddShot": [{"hddShotSerialNo": "S-STALE"}]}}}},
            IlyncRateLimitException("NetInfra API call limit reached (global_min: 120/60s)"),
            IlyncRateLimitException("NetInfra API call limit reached (global_min: 120/60s)"),
        ]

        with override_settings(ILYNC_CLIENT_CACHE_IN_TESTS=True, ILYNC_SHARED_CACHE_IN_TESTS=True):
            try:
                c = IlyncClient()
                self.assertEqual(c.get_task_by_id(tid)["data"]["id"], tid)
                self.assertEqual(c.get_task_execution(tid)["data"]["fieldData"]["trenching"]["hddShot"][0]["hddShotSerialNo"], "S-STALE")

                # Expire fresh keys while leaving :stale intact
                shared_ttl_delete(f"ilync:task_detail:{tid}")
                ttl_delete(f"ilync:task_detail:{tid}")
                shared_ttl_delete(f"ilync:task_exec:{tid}")
                ttl_delete(f"ilync:task_exec:{tid}")

                # Under rate-limit, client still serves stale detail and execution cleanly
                self.assertEqual(c.get_task_by_id(tid)["data"]["id"], tid)
                self.assertEqual(c.get_task_execution(tid)["data"]["fieldData"]["trenching"]["hddShot"][0]["hddShotSerialNo"], "S-STALE")
            finally:
                for suffix in ("detail", "exec"):
                    shared_ttl_delete(f"ilync:task_{suffix}:{tid}")
                    shared_ttl_delete(f"ilync:task_{suffix}:{tid}:stale")
                    ttl_delete(f"ilync:task_{suffix}:{tid}")
                    ttl_delete(f"ilync:task_{suffix}:{tid}:stale")

    def test_partially_saved_counts_as_reflected_execution(self):
        seg = {"id": "seg-ps-1", "status": "PARTIALLY_SAVED"}
        self.assertTrue(has_reflected_execution_data(seg, require_explicit_activity=True))
        self.assertTrue(has_reflected_execution_data(seg, require_explicit_activity=False))

    @patch("apps.integrations.ilync_client.IlyncClient.get_task_execution")
    @patch("apps.integrations.ilync_client.IlyncClient.get_task_children")
    @patch("apps.common.task_scope.get_user_authorized_tasks")
    def test_block_filter_scans_10_task_root_pages_and_expands_only_matching_block(
        self, mock_get_auth_tasks, mock_get_children, mock_get_exec
    ):
        # Page 0 has MOLASAR; Page 1 has AADEL -> both must be scanned at root level,
        # and ONLY AADEL expands children and fetches execution telemetry.
        def auth_side_effect(**kwargs):
            p = kwargs.get("page", 0)
            self.assertEqual(kwargs.get("size"), 10)
            self.assertFalse(kwargs.get("expand_hierarchy"))
            if p == 0:
                return {
                    "results": [
                        {"id": "root-molasar", "depth": 0, "block": "MOLASAR", "district": "NAGAUR", "state": "RAJASTHAN"}
                    ],
                    "totalPages": 2,
                }
            return {
                "results": [
                    {"id": "root-aadel-p1", "depth": 0, "block": "AADEL", "district": "BARMER", "state": "RAJASTHAN"}
                ],
                "totalPages": 2,
            }

        mock_get_auth_tasks.side_effect = auth_side_effect
        mock_get_children.return_value = {
            "success": True,
            "data": [
                {
                    "id": "seg-sadecha-p1",
                    "depth": 2,
                    "status": "PARTIALLY_SAVED",
                    "block": "AADEL",
                    "district": "BARMER",
                    "state": "RAJASTHAN",
                    "routeSnapshot": {"level": "SEGMENT"},
                    "assigneeSnapshot": {"userId": "u1", "name": "Raju"},
                }
            ],
        }
        mock_get_exec.return_value = {
            "success": True,
            "data": {
                "fieldData": {
                    "trenching": {
                        "hddShot": [{"tentativeShotLength": 150}],
                    }
                }
            },
        }

        req = self.factory.get(
            "/api/v1/integrations/tasks/map-view-executions/?state=RAJASTHAN&district=BARMER&block=AADEL&page=0&size=10"
        )
        force_authenticate(req, user=self.admin_user)
        res = IlyncMapViewExecutionsView.as_view()(req)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        # Only root-aadel-p1 expanded children; MOLASAR root skipped
        self.assertEqual(mock_get_children.call_count, 1)
        self.assertEqual(mock_get_children.call_args.args[0], "root-aadel-p1")
        self.assertEqual(mock_get_exec.call_count, 1)
        self.assertEqual(mock_get_exec.call_args.args[0], "seg-sadecha-p1")
        ids = [t["id"] for t in res.data["data"]["results"]]
        self.assertIn("seg-sadecha-p1", ids)

    @patch("apps.common.task_scope.get_user_authorized_tasks")
    @patch("apps.integrations.ilync_client.IlyncClient.get_task_execution")
    def test_map_view_caps_uncached_telemetry_calls_to_25_per_request(
        self, mock_get_exec, mock_get_auth_tasks
    ):
        segs = [
            {
                "id": f"seg-cap-{i:03d}",
                "depth": 2,
                "status": "PARTIALLY_SAVED",
                "updatedAt": f"2026-12-{(i % 28) + 1:02d}T10:00:00Z",
                "routeSnapshot": {"level": "SEGMENT"},
                "locationSnapshot": {"state": "RAJASTHAN", "district": "BARMER", "blockName": "AADEL"},
                "assigneeSnapshot": {"userId": f"u-{i}", "name": f"User {i}"},
            }
            for i in range(35)
        ]
        mock_get_auth_tasks.return_value = {"results": segs, "totalElements": 10, "totalPages": 1}
        mock_get_exec.return_value = {"success": True, "data": {"fieldData": {"trenching": {"hddShot": []}}}}

        req = self.factory.get("/api/v1/integrations/tasks/map-view-executions/?page=0&size=10")
        force_authenticate(req, user=self.admin_user)
        res = IlyncMapViewExecutionsView.as_view()(req)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertLessEqual(mock_get_exec.call_count, 25)
        for i in range(35):
            ttl_delete(f"task_exec:seg-cap-{i:03d}")
