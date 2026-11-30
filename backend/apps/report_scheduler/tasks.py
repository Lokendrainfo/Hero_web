from celery import shared_task


@shared_task(name='report_scheduler.run_due_report_schedules')
def run_due_report_schedules_task():
    from apps.report_scheduler.services.execution_service import ScheduleExecutionService
    return ScheduleExecutionService.run_due_schedules()


@shared_task(name='report_scheduler.execute_report_schedule')
def execute_report_schedule_task(schedule_id: int, triggered_by_id: int | None = None, is_manual: bool = True, ip_address: str = ''):
    from apps.report_scheduler.services.execution_service import ScheduleExecutionService
    return ScheduleExecutionService.execute_schedule_by_id(
        schedule_id=schedule_id,
        triggered_by_id=triggered_by_id,
        is_manual=is_manual,
        ip_address=ip_address,
    )
