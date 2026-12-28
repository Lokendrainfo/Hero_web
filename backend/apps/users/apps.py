import os
import logging
from django.apps import AppConfig

logger = logging.getLogger(__name__)


class UsersConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.users'

    def ready(self):
        import sys
        if 'test' in sys.argv:
            return

        # Disabled by default to prevent multi-worker / management-command polling storms
        # against NetInfra GET /api/users & /api/users/id/{id}. Trigger user sync on-demand
        # via POST /api/v1/users/sync/ or opt-in explicitly with ENABLE_ILYNC_BACKGROUND_USER_SYNC=true.
        if os.environ.get('ENABLE_ILYNC_BACKGROUND_USER_SYNC', '').strip().lower() not in ('1', 'true', 'yes'):
            return

        import threading
        if os.environ.get('RUN_MAIN') != 'true' and os.environ.get('SERVER_GATEWAY_INTERFACE') is not None:
            return

        def run_background_user_sync():
            import time
            while True:
                try:
                    from apps.integrations.ilync_user_sync import fetch_and_sync_all_ilync_users
                    logger.info("Starting background scan for external ILYNC users...")
                    synced = fetch_and_sync_all_ilync_users(max_pages=100, size=100)
                    logger.info(
                        "Background scan completed: %d total synced (created=%s, updated=%s).",
                        len(synced), getattr(synced, 'created', 0), getattr(synced, 'updated', 0)
                    )
                except Exception as e:
                    logger.warning("Background user sync skipped or failed: %s", e)
                time.sleep(3600)

        thread = threading.Thread(target=run_background_user_sync, daemon=True)
        thread.start()
