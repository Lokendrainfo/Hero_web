from django.contrib import admin
from .models import (
    EmailDeliveryAttachment,
    EmailDeliveryHistory,
    EmailSchedule,
    EmailScheduleRecipient,
    EmailScheduleReport,
    ReportRegistry,
    ReportScheduleAuditLog,
    SMTPConfiguration,
)

admin.site.register(ReportRegistry)
admin.site.register(EmailSchedule)
admin.site.register(EmailScheduleReport)
admin.site.register(EmailScheduleRecipient)
admin.site.register(EmailDeliveryHistory)
admin.site.register(EmailDeliveryAttachment)
admin.site.register(ReportScheduleAuditLog)
admin.site.register(SMTPConfiguration)
