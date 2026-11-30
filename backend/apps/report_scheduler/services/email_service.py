import html
import os
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.utils import timezone


class EmailDeliveryService:
    """
    Renders HERO-branded HTML & text emails and dispatches them cleanly via Django's
    configured email backend (`SMTP` or fallback file/console backend in local dev).
    """

    @staticmethod
    def build_download_url(attachment) -> str:
        base = str(getattr(settings, 'HERO_PUBLIC_URL', 'https://hero.pramaanu.co.in')).rstrip('/')
        return f"{base}/api/v1/report-scheduler/attachments/{attachment.download_token}/download/"

    @classmethod
    def render_email_payload(
        cls,
        schedule,
        report_items: list[dict],
        generated_at=None,
        is_test: bool = False,
    ) -> dict:
        try:
            tz = ZoneInfo(schedule.timezone or 'Asia/Kolkata')
        except Exception:
            tz = ZoneInfo('Asia/Kolkata')
        gen_local = (generated_at or timezone.now()).astimezone(tz)
        gen_str = gen_local.strftime('%d-%b-%Y %H:%M %Z')

        subject = f"[TEST] {schedule.email_subject}" if is_test else schedule.email_subject
        msg_html = html.escape(schedule.email_message or 'Please find the scheduled HERO operational reports below.').replace('\n', '<br/>')

        rows_html = ''
        rows_txt = []
        for item in report_items:
            att = item['attachment']
            period_label = item.get('period_label') or 'All Time'
            dl_url = cls.build_download_url(att)
            size_kb = max(1, round((att.file_size_bytes or 0) / 1024))
            mode_badge = 'Secure Link' if att.is_link_only else f'Attached ({size_kb} KB)'
            rows_html += (
                f"<tr>"
                f"<td style='padding:10px 12px;border-bottom:1px solid #E2E8F0;font-weight:600;color:#0F172A;'>{html.escape(item['report_name'])}</td>"
                f"<td style='padding:10px 12px;border-bottom:1px solid #E2E8F0;color:#475569;'>{html.escape(period_label)}</td>"
                f"<td style='padding:10px 12px;border-bottom:1px solid #E2E8F0;color:#0F2C59;font-weight:600;'>{html.escape(att.file_format)}</td>"
                f"<td style='padding:10px 12px;border-bottom:1px solid #E2E8F0;'>"
                f"<span style='font-size:12px;color:#005C8A;'>{html.escape(mode_badge)}</span><br/>"
                f"<a href='{html.escape(dl_url)}' style='font-size:12px;color:#0284C7;text-decoration:underline;'>{html.escape(att.file_name)}</a>"
                f"</td>"
                f"</tr>"
            )
            rows_txt.append(f"- {item['report_name']} | {period_label} | {att.file_format} | {dl_url}")

        test_banner = (
            "<div style='background:#FEF3C7;border:1px solid #F59E0B;color:#92400E;padding:8px 14px;border-radius:6px;margin-bottom:14px;font-size:12px;font-weight:600;'>"
            "TEST EMAIL PREVIEW — Triggered manually before schedule activation."
            "</div>"
            if is_test else ""
        )

        html_body = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#F1F5F9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0F172A;">
  <div style="max-width:680px;margin:0 auto;background:#FFFFFF;border-radius:10px;overflow:hidden;border:1px solid #CBD5E1;">
    <div style="background:linear-gradient(135deg,#0F2C59 0%,#005C8A 100%);padding:20px 24px;color:#FFFFFF;">
      <div style="display:flex;align-items:center;gap:12px;">
        <div style="width:36px;height:36px;border-radius:8px;background:#FFFFFF;color:#0F2C59;font-weight:900;font-size:18px;line-height:36px;text-align:center;display:inline-block;">H</div>
        <div style="display:inline-block;vertical-align:top;margin-left:10px;">
          <div style="font-size:16px;font-weight:700;letter-spacing:0.3px;">HERO Portal Automated Reports</div>
          <div style="font-size:12px;opacity:0.85;">Schedule: {html.escape(schedule.name)}</div>
        </div>
      </div>
    </div>
    <div style="padding:24px;">
      {test_banner}
      <p style="margin:0 0 16px;font-size:14px;line-height:1.6;color:#334155;">{msg_html}</p>
      <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:12px 16px;margin-bottom:18px;font-size:12.5px;color:#475569;">
        <strong>Schedule:</strong> {html.escape(schedule.name)}<br/>
        <strong>Frequency:</strong> {html.escape(schedule.frequency_type)} ({html.escape(schedule.timezone)})<br/>
        <strong>Generated At:</strong> {html.escape(gen_str)}
      </div>
      <table style="width:100%;border-collapse:collapse;font-size:13px;border:1px solid #E2E8F0;border-radius:6px;">
        <thead>
          <tr style="background:#0F2C59;color:#FFFFFF;text-align:left;">
            <th style="padding:10px 12px;">Report</th>
            <th style="padding:10px 12px;">Period</th>
            <th style="padding:10px 12px;">Format</th>
            <th style="padding:10px 12px;">Delivery / Link</th>
          </tr>
        </thead>
        <tbody>{rows_html}</tbody>
      </table>
      <p style="margin:18px 0 0;font-size:11.5px;color:#64748B;">
        Secure report links require an authenticated HERO Portal session. For access issues, contact your HERO Portal administrator.
      </p>
    </div>
  </div>
</body>
</html>"""

        text_body = (
            f"HERO Portal Automated Reports\n"
            f"Schedule: {schedule.name}\n"
            f"Generated At: {gen_str}\n\n"
            f"{schedule.email_message or ''}\n\n"
            f"Included Reports:\n" + "\n".join(rows_txt)
        )
        return {'subject': subject, 'html_body': html_body, 'text_body': text_body}

    @classmethod
    def send_email(
        cls,
        subject: str,
        text_body: str,
        html_body: str,
        to_emails: list[str],
        cc_emails: list[str] | None = None,
        bcc_emails: list[str] | None = None,
        attachments: list | None = None,
    ):
        backend_path = getattr(settings, 'EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
        if 'filebased' in backend_path and getattr(settings, 'EMAIL_FILE_PATH', None):
            os.makedirs(settings.EMAIL_FILE_PATH, exist_ok=True)

        conn = get_connection(fail_silently=False)
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'HERO Portal Reports <noreply@hero.pramaanu.co.in>'),
            to=to_emails,
            cc=cc_emails or [],
            bcc=bcc_emails or [],
            connection=conn,
        )
        msg.attach_alternative(html_body, 'text/html')

        storage_dir = str(settings.REPORT_SCHEDULER_STORAGE_DIR)
        for att in attachments or []:
            if att.is_link_only:
                continue
            abs_path = os.path.join(storage_dir, att.file_path)
            if os.path.exists(abs_path):
                with open(abs_path, 'rb') as fh:
                    msg.attach(att.file_name, fh.read(), att.content_type)

        msg.send(fail_silently=False)
