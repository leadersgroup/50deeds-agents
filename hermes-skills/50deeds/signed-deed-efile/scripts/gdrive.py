#!/usr/bin/env python3
"""Google Drive helper for the signed-deed intake. Prints JSON on stdout.

    python3 gdrive.py find-case <order_id>
    python3 gdrive.py signed-status <case_folder_id> [--since <ISO time>]
    python3 gdrive.py ensure-folders <case_folder_id>
    python3 gdrive.py upload <parent_folder_id> <local_file> [--name <name>]

Uses this profile's Google sign-in ($HERMES_HOME/google_token.json and
google_client_secret.json, shared from coo by google-share). Never deletes,
moves or renames anything. Uses the preinstalled google-api-python-client.
"""
import argparse
import json
import os
import pathlib
import re
import sys

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

FOLDER = "application/vnd.google-apps.folder"
FIELDS = "id,name,mimeType,createdTime,modifiedTime,parents,webViewLink,trashed"


def out(obj, code=0):
    print(json.dumps(obj, indent=2))
    sys.exit(code)


def service():
    home = pathlib.Path(os.environ.get("HERMES_HOME", pathlib.Path.home() / ".hermes"))
    tok_path, sec_path = home / "google_token.json", home / "google_client_secret.json"
    if not tok_path.exists():
        out({"error": f"no Google sign-in at {tok_path}. Sign coo in to Google; google-share copies it here."}, 2)
    info = json.loads(tok_path.read_text())
    if sec_path.exists() and not (info.get("client_id") and info.get("client_secret")):
        sec = json.loads(sec_path.read_text())
        sec = sec.get("installed") or sec.get("web") or sec
        info.setdefault("client_id", sec.get("client_id"))
        info.setdefault("client_secret", sec.get("client_secret"))
    info.setdefault("token_uri", "https://oauth2.googleapis.com/token")
    creds = Credentials.from_authorized_user_info(info)
    if not creds.valid:
        creds.refresh(Request())  # in memory only; google-share owns the file
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def q(text):
    return text.replace("\\", "\\\\").replace("'", "\\'")


def children(svc, parent, extra=""):
    res, page = [], None
    while True:
        r = svc.files().list(q=f"'{parent}' in parents and trashed=false{extra}", fields=f"nextPageToken,files({FIELDS})",
                             pageSize=200, pageToken=page, supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        res += r.get("files", [])
        page = r.get("nextPageToken")
        if not page:
            return res


def find_case(svc, order_id):
    tried = []
    for term in dict.fromkeys([order_id, order_id[-6:]]):
        tried.append(term)
        r = svc.files().list(q=f"name contains '{q(term)}' and mimeType='{FOLDER}' and trashed=false",
                             fields=f"files({FIELDS})", pageSize=50,
                             supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        hits = [f for f in r.get("files", []) if term in f["name"] and " copy" not in f["name"].lower()]
        if hits:
            # Prefer the folder whose name starts with the ID ("<id> - <address>"), then the one with most files.
            hits.sort(key=lambda f: (not f["name"].startswith(term), -len(children(svc, f["id"]))))
            best = hits[0]
            return {"folder_id": best["id"], "name": best["name"], "link": best.get("webViewLink"),
                    "matched_on": term, "candidates": [{"id": h["id"], "name": h["name"]} for h in hits]}
    return {"folder_id": None, "tried": tried}


def sub(svc, parent, name):
    for f in children(svc, parent, f" and mimeType='{FOLDER}'"):
        if f["name"].strip().lower() == name:
            return f
    return None


def signed_status(svc, case_id, since):
    signed = sub(svc, case_id, "signed")
    if not signed:
        return {"signed_id": None, "efile_id": None, "files": [], "newer_than_since": [], "next_name": "signed.pdf"}
    efile = sub(svc, signed["id"], "efile")
    files = [f for f in children(svc, signed["id"]) if f["mimeType"] != FOLDER]
    newer = [f for f in files if since and f["createdTime"] >= since]
    nums = [1 if f["name"].lower() == "signed.pdf" else int(m.group(1))
            for f in files if (m := re.fullmatch(r"signed(?: (\d+))?\.pdf", f["name"].lower()))]
    nxt = "signed.pdf" if not nums else f"signed {max(nums) + 1}.pdf"
    return {"signed_id": signed["id"], "signed_link": signed.get("webViewLink"),
            "efile_id": efile["id"] if efile else None, "efile_link": efile.get("webViewLink") if efile else None,
            "files": [{"name": f["name"], "createdTime": f["createdTime"], "link": f.get("webViewLink")} for f in files],
            "newer_than_since": [f["name"] for f in newer], "next_name": nxt}


def ensure(svc, parent, name):
    f = sub(svc, parent, name)
    if f:
        return f
    return svc.files().create(body={"name": name, "mimeType": FOLDER, "parents": [parent]},
                              fields=FIELDS, supportsAllDrives=True).execute()


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("find-case"); a.add_argument("order_id")
    a = sp.add_parser("signed-status"); a.add_argument("case_folder_id"); a.add_argument("--since")
    a = sp.add_parser("ensure-folders"); a.add_argument("case_folder_id")
    a = sp.add_parser("upload"); a.add_argument("parent_id"); a.add_argument("path"); a.add_argument("--name")
    args = ap.parse_args()
    svc = service()
    try:
        if args.cmd == "find-case":
            out(find_case(svc, args.order_id))
        if args.cmd == "signed-status":
            out(signed_status(svc, args.case_folder_id, args.since))
        if args.cmd == "ensure-folders":
            s = ensure(svc, args.case_folder_id, "signed")
            e = ensure(svc, s["id"], "efile")
            out({"signed_id": s["id"], "signed_link": s.get("webViewLink"), "efile_id": e["id"], "efile_link": e.get("webViewLink")})
        if args.cmd == "upload":
            p = pathlib.Path(args.path)
            if not p.is_file():
                out({"error": f"no such file {p}"}, 2)
            name = args.name or p.name
            if any(f["name"] == name for f in children(svc, args.parent_id)):
                out({"error": f"'{name}' already exists in that folder; pick another name (never overwrite)"}, 3)
            f = svc.files().create(body={"name": name, "parents": [args.parent_id]},
                                   media_body=MediaFileUpload(str(p), mimetype="application/pdf", resumable=True),
                                   fields=FIELDS, supportsAllDrives=True).execute()
            out({"id": f["id"], "name": f["name"], "link": f.get("webViewLink"), "bytes": p.stat().st_size})
    except Exception as e:  # report, don't trace-dump
        msg = str(e)
        hint = " (the shared Google sign-in may be read-only; coo must sign in again with Drive write access)" if "insufficient" in msg.lower() or "403" in msg else ""
        out({"error": msg[:500] + hint}, 1)


if __name__ == "__main__":
    main()
