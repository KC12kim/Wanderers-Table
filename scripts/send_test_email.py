"""Send one test email with the current email settings, to check they work.

Usage (from the project folder, with .env filled in):
    python scripts/send_test_email.py you@example.com

The app sends email in the background and only logs failures, so a wrong
setting is easy to miss. This script sends right away and prints the error.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

from cafe.mailer import BrevoMailer, SmtpMailer, mailer_from_env

SUBJECT = "Test email - The Wanderer's Table"
TEXT = "If you can read this, password reset emails are set up correctly."


def main():
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print(__doc__)
        sys.exit(1)
    to = sys.argv[1].strip()
    load_dotenv()

    try:
        mailer = mailer_from_env()
    except RuntimeError as err:
        sys.exit(f"Setup problem: {err}")

    if isinstance(mailer, BrevoMailer):
        import json
        import urllib.error
        import urllib.request

        print(f"Sending through Brevo as {mailer.sender_email} to {to} ...")
        sender = {"email": mailer.sender_email}
        if mailer.sender_name:
            sender["name"] = mailer.sender_name
        payload = {"sender": sender, "to": [{"email": to}], "subject": SUBJECT, "textContent": TEXT}
        request = urllib.request.Request(
            BrevoMailer.API_URL, data=json.dumps(payload).encode(), method="POST",
            headers={"api-key": mailer.api_key, "Content-Type": "application/json",
                     "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20):
                pass
        except urllib.error.HTTPError as err:
            sys.exit(f"Brevo refused it ({err.code}): {err.read().decode(errors='replace')}")
        except Exception as err:
            sys.exit(f"Could not reach Brevo: {err}")

    elif isinstance(mailer, SmtpMailer) and mailer.host:
        import smtplib
        import ssl
        from email.message import EmailMessage

        print(f"Sending through {mailer.host}:{mailer.port} as {mailer.sender} to {to} ...")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = mailer.sender, to, SUBJECT
        msg.set_content(TEXT)
        try:
            context = ssl.create_default_context()
            if mailer.port == 465:
                server = smtplib.SMTP_SSL(mailer.host, mailer.port, timeout=20, context=context)
            else:
                server = smtplib.SMTP(mailer.host, mailer.port, timeout=20)
                server.starttls(context=context)
            with server:
                if mailer.username:
                    server.login(mailer.username, mailer.password)
                server.send_message(msg)
        except smtplib.SMTPAuthenticationError as err:
            sys.exit(f"Login refused: {err}\nFor Gmail, SMTP_PASSWORD must be an App Password, "
                     "not your normal Gmail password.")
        except Exception as err:
            sys.exit(f"Could not send: {err}")

    else:
        sys.exit("No email settings found. Set BREVO_API_KEY + MAIL_FROM, or SMTP_HOST + "
                 "SMTP_USERNAME + SMTP_PASSWORD + MAIL_FROM, in .env.")

    print("Sent. Check the inbox (and the spam folder).")


if __name__ == "__main__":
    main()
