import json
from django.core.management.base import BaseCommand
from apps.report_scheduler.services.execution_service import ScheduleExecutionService
from apps.report_scheduler.services.registry_service import ReportRegistryService


class Command(BaseCommand):
    help = "Executes all active HERO Email Report Schedules whose next_run_at <= now (database-backed cron job)."

    def handle(self, *args, **options):
        ReportRegistryService.ensure_default_reports()
        results = ScheduleExecutionService.run_due_schedules()
        self.stdout.write(
            self.style.SUCCESS(f"Processed {len(results)} due report schedule(s): {json.dumps(results, default=str)}")
        )
