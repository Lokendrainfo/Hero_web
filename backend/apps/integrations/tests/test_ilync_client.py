from unittest.mock import patch, MagicMock
from django.test import TestCase
import requests
from apps.integrations.ilync_client import IlyncClient
from apps.integrations.exceptions import (
    IlyncAPIException,
    IlyncAuthException,
    IlyncTimeoutException,
    IlyncNotFoundException
)

class IlyncClientTestCase(TestCase):
    def setUp(self):
        self.client = IlyncClient()

    @patch('apps.integrations.ilync_auth.IlyncAuthManager.apply_auth_headers', return_value={'Accept': 'application/json'})
    @patch.object(requests.Session, 'request')
    def test_get_vendors_success(self, mock_request, _mock_auth):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "success": True,
            "content": [{"id": "v101", "name": "Apex Vendor"}],
            "totalElements": 1,
            "totalPages": 1
        }
        mock_request.return_value = mock_resp

        res = self.client.get_vendors(page=0, size=10)
        self.assertEqual(len(res['content']), 1)
        self.assertEqual(res['content'][0]['name'], "Apex Vendor")
        mock_request.assert_called_once()

    @patch.object(requests.Session, 'request')
    def test_get_vendor_by_id_success(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"id": "v101", "name": "Apex Vendor"}
        mock_request.return_value = mock_resp

        res = self.client.get_vendor_by_id("v101")
        self.assertEqual(res['id'], "v101")
        self.assertEqual(res['name'], "Apex Vendor")

    @patch.object(requests.Session, 'request')
    def test_get_users_success(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [{"id": 1, "username": "admin_user"}],
            "totalElements": 1
        }
        mock_request.return_value = mock_resp

        res = self.client.get_users(page=0, size=10)
        self.assertEqual(res['content'][0]['username'], "admin_user")

    @patch.object(requests.Session, 'request')
    def test_stock_issue_search_success(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"issues": [{"issueId": "ISS-1"}]}
        mock_request.return_value = mock_resp

        res = self.client.search_stock_issues({"query": "fluid"})
        self.assertEqual(res['issues'][0]['issueId'], "ISS-1")

    @patch.object(requests.Session, 'request')
    def test_stock_balance_search_success(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"balances": [{"itemId": "STK-1"}]}
        mock_request.return_value = mock_resp

        res = self.client.search_stock_balance({"query": ""})
        self.assertEqual(res['balances'][0]['itemId'], "STK-1")

    @patch.object(requests.Session, 'request')
    def test_stock_items_search_success(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"items": [{"id": "STK-1"}]}
        mock_request.return_value = mock_resp

        res = self.client.search_stock_items({"query": ""})
        self.assertEqual(res['items'][0]['id'], "STK-1")

    @patch.object(requests.Session, 'request')
    def test_401_authentication_error(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_request.return_value = mock_resp

        with self.assertRaises(IlyncAuthException):
            self.client.get_vendors()

    @patch.object(requests.Session, 'request')
    def test_404_not_found_error(self, mock_request):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_request.return_value = mock_resp

        with self.assertRaises(IlyncNotFoundException):
            self.client.get_vendor_by_id("nonexistent")

    @patch.object(requests.Session, 'request')
    def test_timeout_error(self, mock_request):
        mock_request.side_effect = requests.exceptions.ConnectTimeout()

        with self.assertRaises(IlyncTimeoutException):
            self.client.get_vendors()

    @patch.object(requests.Session, 'request')
    def test_numeric_local_vendor_id_never_calls_upstream(self, mock_request):
        for bad_id in ('17', '22', '', None, 'null'):
            with self.assertRaises(IlyncNotFoundException):
                self.client.get_vendor_by_id(bad_id)
        mock_request.assert_not_called()

    @patch('apps.integrations.ilync_auth.IlyncAuthManager.apply_auth_headers', return_value={'Accept': 'application/json'})
    @patch.object(requests.Session, 'request')
    def test_404_task_execution_is_negative_cached_without_repeat_calls(self, mock_request, _mock_auth):
        from django.test import override_settings
        from apps.common.ttl_cache import shared_ttl_delete

        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_request.return_value = mock_resp

        with override_settings(ILYNC_CLIENT_CACHE_IN_TESTS=True, ILYNC_SHARED_CACHE_IN_TESTS=True):
            shared_ttl_delete('ilync:task_exec:task-missing-404')
            with self.assertRaises(IlyncNotFoundException):
                self.client.get_task_execution('task-missing-404')
            with self.assertRaises(IlyncNotFoundException):
                self.client.get_task_execution('task-missing-404')

        mock_request.assert_called_once()

    @patch('apps.integrations.ilync_auth.IlyncAuthManager.apply_auth_headers', return_value={'Accept': 'application/json'})
    @patch.object(requests.Session, 'request')
    def test_404_vendor_detail_is_negative_cached_without_repeat_calls(self, mock_request, _mock_auth):
        from django.test import override_settings
        from apps.common.ttl_cache import shared_ttl_delete

        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_request.return_value = mock_resp

        shared_ttl_delete('ilync:vendor_detail:69ef99865983e6e230cde999')
        with override_settings(ILYNC_CLIENT_CACHE_IN_TESTS=True, ILYNC_SHARED_CACHE_IN_TESTS=True):
            shared_ttl_delete('ilync:vendor_detail:69ef99865983e6e230cde999')
            with self.assertRaises(IlyncNotFoundException):
                self.client.get_vendor_by_id('69ef99865983e6e230cde999')
            with self.assertRaises(IlyncNotFoundException):
                self.client.get_vendor_by_id('69ef99865983e6e230cde999')

        mock_request.assert_called_once()

    @patch('apps.integrations.ilync_auth.IlyncAuthManager.apply_auth_headers', return_value={'Accept': 'application/json'})
    @patch.object(requests.Session, 'request')
    def test_global_per_minute_call_limit_blocks_excess(self, mock_request, _mock_auth):
        import time
        from django.test import override_settings
        from apps.common.ttl_cache import ttl_delete
        from apps.integrations.exceptions import IlyncRateLimitException

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"success": True, "data": {}}
        mock_request.return_value = mock_resp

        now = time.time()
        ttl_delete(f"rl:global_min:{int(now // 60)}")
        ttl_delete(f"rl:global_hour:{int(now // 3600)}")
        ttl_delete(f"rl:global_day:{int(now // 86400)}")
        ttl_delete("ilync:rl:backoff")

        with override_settings(
            ILYNC_RATE_LIMIT_IN_TESTS=True,
            ILYNC_MAX_CALLS_PER_MINUTE=3,
            ILYNC_MAX_CALLS_PER_HOUR=100,
            ILYNC_MAX_CALLS_PER_DAY=1000,
        ):
            for i in range(3):
                self.client.get(f"api/tasks/t-{i}")
            with self.assertRaises(IlyncRateLimitException):
                self.client.get("api/tasks/t-excess")

        self.assertEqual(mock_request.call_count, 3)

    @patch('apps.integrations.ilync_auth.IlyncAuthManager.apply_auth_headers', return_value={'Accept': 'application/json'})
    @patch.object(requests.Session, 'request')
    def test_endpoint_execution_call_limit_and_429_cooldown(self, mock_request, _mock_auth):
        import time
        from django.test import override_settings
        from apps.common.ttl_cache import ttl_delete
        from apps.integrations.exceptions import IlyncRateLimitException

        mock_resp_ok = MagicMock()
        mock_resp_ok.status_code = 200
        mock_resp_ok.json.return_value = {"success": True, "data": {"ok": True}}

        mock_resp_429 = MagicMock()
        mock_resp_429.status_code = 429
        mock_resp_429.headers = {"Retry-After": "30"}
        mock_request.side_effect = [mock_resp_ok, mock_resp_429]

        now = time.time()
        ttl_delete(f"rl:global_min:{int(now // 60)}")
        ttl_delete(f"rl:ep_task_exec_min:{int(now // 60)}")
        ttl_delete("ilync:rl:backoff")

        with override_settings(
            ILYNC_RATE_LIMIT_IN_TESTS=True,
            ILYNC_MAX_CALLS_PER_MINUTE=50,
            ILYNC_MAX_EXECUTION_CALLS_PER_MINUTE=2,
        ):
            self.client.get("api/task-executions/exec-1")
            with self.assertRaises(IlyncRateLimitException):
                self.client.get("api/task-executions/exec-2")
            # Next call must be blocked immediately by 429 cooldown without hitting upstream
            with self.assertRaises(IlyncRateLimitException):
                self.client.get("api/task-executions/exec-3")

        self.assertEqual(mock_request.call_count, 2)
        ttl_delete("ilync:rl:backoff")

    @patch('apps.integrations.ilync_auth.IlyncAuthManager.apply_auth_headers', return_value={'Accept': 'application/json'})
    @patch.object(requests.Session, 'request')
    def test_get_tasks_by_vendor_caches_and_falls_back_to_stale_on_rate_limit(self, mock_request, _mock_auth):
        from django.test import override_settings
        from apps.common.ttl_cache import shared_ttl_delete
        from apps.integrations.exceptions import IlyncRateLimitException

        vid = '6ab5259f62ec0df071eddc04'
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"success": True, "data": [{"id": "t-1"}]}
        mock_request.return_value = mock_resp

        with override_settings(ILYNC_CLIENT_CACHE_IN_TESTS=True, ILYNC_SHARED_CACHE_IN_TESTS=True):
            shared_ttl_delete(f'ilync:vendor_tasks:{vid}')
            shared_ttl_delete(f'ilync:vendor_tasks:{vid}:stale')

            res1 = self.client.get_tasks_by_vendor(vid)
            res2 = self.client.get_tasks_by_vendor(vid)
            self.assertEqual(res1['data'][0]['id'], 't-1')
            self.assertEqual(res2['data'][0]['id'], 't-1')
            mock_request.assert_called_once()

            # Simulate fresh cache expiration + upstream rate limit -> must serve stale
            shared_ttl_delete(f'ilync:vendor_tasks:{vid}')
            with patch.object(self.client, 'get', side_effect=IlyncRateLimitException("rate limit")):
                res3 = self.client.get_tasks_by_vendor(vid)
            self.assertEqual(res3['data'][0]['id'], 't-1')

            shared_ttl_delete(f'ilync:vendor_tasks:{vid}')
            shared_ttl_delete(f'ilync:vendor_tasks:{vid}:stale')

