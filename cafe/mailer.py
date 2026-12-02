"""Outgoing email (used for "Forgot password" links).

Two ways to send, chosen by environment variables (see .env.example):
  * BREVO_API_KEY set -> Brevo's HTTPS API (works on Render's free plan,
    which blocks outgoing SMTP).
  * otherwise SMTP_* settings (e.g. Gmail with an App Password).
If neither is set, nothing is sent: the message is written to the server log
instead, so the reset flow can still be tried locally.
"""

import json
import logging
import os
import smtplib
import ssl
import threading
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import parseaddr

log = logging.getLogger(__name__)


def mailer_from_env():
    if (os.environ.get("BREVO_API_KEY") or "").strip():
        return BrevoMailer.from_env()
    return SmtpMailer.from_env()


class BrevoMailer:
    """Sends through Brevo's transactional email API (https://www.brevo.com)."""

    API_URL = "https://api.brevo.com/v3/smtp/email"

    def __init__(self, api_key, sender):
        self.api_key = api_key
        self.sender_name, self.sender_email = parseaddr(sender)

    @classmethod
    def from_env(cls):
        sender = (os.environ.get("MAIL_FROM") or "").strip()
        if "@" not in sender:
            raise RuntimeError("MAIL_FROM must be set to a sender address you verified in Brevo.")
        return cls(os.environ["BREVO_API_KEY"].strip(), sender)

    def send(self, to, subject, text):
        """Send in the background so the request returns right away."""
        sender = {"email": self.sender_email}
        if self.sender_name:
            sender["name"] = self.sender_name
        payload = {"sender": sender, "to": [{"email": to}], "subject": subject, "textContent": text}
        threading.Thread(target=self._deliver, args=(payload,), daemon=True).start()

    def _deliver(self, payload):
        request = urllib.request.Request(
            self.API_URL,
            data=json.dumps(payload).encode(),
            headers={"api-key": self.api_key, "Content-Type": "application/json",
                     "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20):
                pass
        except urllib.error.HTTPError as err:
            log.error("Brevo refused the email to %s: %s %s",
                      payload["to"][0]["email"], err.code, err.read().decode(errors="replace"))
        except Exception:
            log.exception("Could not send email to %s via Brevo", payload["to"][0]["email"])


class SmtpMailer:
    def __init__(self, host, port, username, password, sender):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.sender = sender

    @classmethod
    def from_env(cls):
        host = (os.environ.get("SMTP_HOST") or "").strip()
        username = (os.environ.get("SMTP_USERNAME") or "").strip()
        return cls(
            host=host,
            port=int(os.environ.get("SMTP_PORT") or 587),
            username=username,
            password=os.environ.get("SMTP_PASSWORD") or "",
            sender=(os.environ.get("MAIL_FROM") or username or "no-reply@localhost").strip(),
        )

    def send(self, to, subject, text):
        """Send in the background so the request returns right away (and takes
        the same time whether or not the email address has an account)."""
        if not self.host:
            log.warning("SMTP_HOST is not set; email not sent.\nTo: %s\nSubject: %s\n\n%s", to, subject, text)
            return
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text)
        threading.Thread(target=self._deliver, args=(msg,), daemon=True).start()

    def _deliver(self, msg):
        try:
            context = ssl.create_default_context()
            if self.port == 465:
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=20, context=context)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=20)
                server.starttls(context=context)
            with server:
                if self.username:
                    server.login(self.username, self.password)
                server.send_message(msg)
        except Exception:
            log.exception("Could not send email to %s", msg["To"])
