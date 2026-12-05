#!/usr/bin/env python3
"""Send the intake report from admin@50deeds.com through the Zoho Mail API.

    python3 send_report.py --subject "<subject>" --html-file <report.html> [--dry-run]

Railway blocks SMTP on this plan, so this uses Zoho's HTTPS API with a
refresh token. Variables (in this profile's .env, written by the bootstrap
from Railway): ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_REFRESH_TOKEN, and
optionally ZOHO_ACCOUNT_ID (default: admin@50deeds.com's account),
ZOHO_ACCOUNTS_HOST (default accounts.zoho.com), ZOHO_MAIL_HOST
(default mail.zoho.com).

The recipient is fixed: RECORDER_REPORT_TO, default order@50deeds.com, and it
must be a 50deeds.com address. This script cannot email a client.
"""
import argparse
import json
import os
import pathlib
import sys

import requests

FROM = "admin@50deeds.com"


def out(obj, code=0):
    print(json.dumps(obj, indent=2))
    sys.exit(code)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", required=True)
    ap.add_argument("--html-file", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    to = os.environ.get("RECORDER_REPORT_TO", "order@50deeds.com").strip()
    if not to.lower().endswith("@50deeds.com") or "," in to or ";" in to:
        out({"error": f"refusing to send to {to!r}: reports go to one internal 50deeds.com address only"}, 2)
    html = pathlib.Path(a.html_file).read_text()
    if a.dry_run:
        out({"dry_run": True, "from": FROM, "to": to, "subject": a.subject, "chars": len(html)})

    need = ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        out({"error": f"missing {', '.join(missing)} (set them in Railway and redeploy)"}, 2)
    acct_host = os.environ.get("ZOHO_ACCOUNTS_HOST", "accounts.zoho.com")
    mail_host = os.environ.get("ZOHO_MAIL_HOST", "mail.zoho.com")
    account = os.environ.get("ZOHO_ACCOUNT_ID", "7933265000000008002")

    t = requests.post(f"https://{acct_host}/oauth/v2/token", timeout=30, data={
        "grant_type": "refresh_token", "refresh_token": os.environ["ZOHO_REFRESH_TOKEN"],
        "client_id": os.environ["ZOHO_CLIENT_ID"], "client_secret": os.environ["ZOHO_CLIENT_SECRET"]})
    token = t.json().get("access_token") if t.ok else None
    if not token:
        out({"error": f"Zoho token refresh failed (HTTP {t.status_code}): {t.text[:200]}"}, 1)
    r = requests.post(f"https://{mail_host}/api/accounts/{account}/messages", timeout=60,
                      headers={"Authorization": f"Zoho-oauthtoken {token}"},
                      json={"fromAddress": FROM, "toAddress": to, "subject": a.subject,
                            "content": html, "mailFormat": "html"})
    if not r.ok:
        out({"error": f"Zoho send failed (HTTP {r.status_code}): {r.text[:300]}"}, 1)
    out({"sent": True, "to": to, "subject": a.subject})


if __name__ == "__main__":
    main()
