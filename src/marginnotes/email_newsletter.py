"""Automated newsletter email delivery to saved Subscribers via Gmail SMTP or Resend (Step 1.60)."""

from __future__ import annotations

import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

import requests

from marginnotes.config import get_env
from marginnotes.sheets import ControlPanelClient


def build_email_html(
    *,
    title: str,
    body_html: str,
    newsletter_url: str,
    youtube_url: str = "",
) -> str:
    """Wrap the compiled essay HTML in an email-client-safe template."""
    yt_block = (
        f'<p style="background:#FFF1F2;border-left:4px solid #E94560;padding:12px 16px;">'
        f'<strong>Watch the 60–90s YouTube Short:</strong> '
        f'<a href="{youtube_url}" style="color:#E94560;">{youtube_url}</a></p>'
        if youtube_url
        else ""
    )
    return f"""<!doctype html>
<html>
<body style="font-family:Georgia,serif;background:#FAF8F5;color:#16161A;padding:24px;line-height:1.65;">
  <div style="max-width:640px;margin:0 auto;background:#FFFFFF;padding:28px;border-radius:12px;border:1px solid #E5E7EB;">
    <div style="font-family:sans-serif;font-size:12px;font-weight:700;color:#E94560;letter-spacing:0.08em;">MARGIN NOTES</div>
    <h1 style="color:#1A1A2E;margin:8px 0 16px;">{title}</h1>
    {yt_block}
    <div>{body_html}</div>
    <hr style="border:none;border-top:1px solid #E5E7EB;margin:24px 0;"/>
    <p style="font-family:sans-serif;font-size:13px;color:#6B7280;">
      Read online: <a href="{newsletter_url}" style="color:#E94560;">{newsletter_url}</a>
    </p>
  </div>
</body>
</html>
"""


def _send_via_resend(api_key: str, email_from: str, to_email: str, subject: str, html_body: str) -> None:
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"from": email_from, "to": [to_email], "subject": subject, "html": html_body},
        timeout=20,
    )
    resp.raise_for_status()


def _send_via_smtp(
    host: str,
    port: int,
    user: str,
    app_password: str,
    email_from: str,
    to_email: str,
    subject: str,
    html_body: str,
) -> None:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = email_from
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(host, port, timeout=20) as server:
        server.starttls()
        server.login(user, app_password)
        server.sendmail(email_from, [to_email], msg.as_string())


def send_newsletter_to_subscribers(
    *,
    title: str,
    body_html: str,
    newsletter_url: str,
    youtube_url: str = "",
    subscribers: list[dict[str, Any]] | None = None,
    sheet_client: ControlPanelClient | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Email the published English newsletter to every active subscriber in the Subscribers tab."""
    if subscribers is None:
        client = sheet_client or ControlPanelClient()
        subscribers = client.get_subscribers(active_only=True)

    recipients = [str(s.get("Email", "")).strip() for s in subscribers if str(s.get("Email", "")).strip()]
    subject = f"Margin Notes: {title}"
    html_payload = build_email_html(
        title=title,
        body_html=body_html,
        newsletter_url=newsletter_url,
        youtube_url=youtube_url,
    )

    if dry_run or not recipients:
        return {
            "dry_run": dry_run,
            "provider": "dry-run" if dry_run else "none",
            "recipient_count": len(recipients),
            "recipients": recipients,
            "subject": subject,
            "sent": [],
            "failed": [],
        }

    resend_key = get_env("RESEND_API_KEY")
    smtp_user = get_env("SMTP_USER")
    smtp_pass = get_env("SMTP_APP_PASSWORD")
    smtp_host = get_env("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(get_env("SMTP_PORT", "587") or 587)
    email_from = get_env("EMAIL_FROM") or smtp_user or "Margin Notes <onboarding@resend.dev>"

    if not resend_key and not (smtp_user and smtp_pass):
        raise RuntimeError(
            "Email delivery not configured: set either RESEND_API_KEY or SMTP_USER + SMTP_APP_PASSWORD in .env."
        )

    provider = "resend" if resend_key else "smtp"
    sent: list[str] = []
    failed: list[dict[str, str]] = []

    for addr in recipients:
        try:
            if resend_key:
                _send_via_resend(resend_key, email_from, addr, subject, html_payload)
            else:
                _send_via_smtp(smtp_host, smtp_port, smtp_user, smtp_pass, email_from, addr, subject, html_payload)
            sent.append(addr)
        except Exception as exc:
            failed.append({"email": addr, "error": str(exc)})

    return {
        "dry_run": False,
        "provider": provider,
        "recipient_count": len(recipients),
        "sent": sent,
        "failed": failed,
    }
