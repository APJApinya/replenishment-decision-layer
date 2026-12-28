"""Read the campaign Google Sheet without making it public.

The app signs in as a Google service account: a robot user with its own email
address. The sheet's owner shares the sheet with that address as Viewer, so the
sheet stays private and the app can never change it.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, timedelta

URL = "https://sheets.googleapis.com/v4/spreadsheets/{}/values:batchGet"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
TABS = ("Campaigns", "Results")
DATES = ("Start date", "End date")


class SheetError(Exception):
    """Something the user can fix, in words they can act on."""


def sheet_id(link: str) -> str:
    found = re.search(r"/spreadsheets/d/([\w-]{20,})", link)
    if not found:
        raise SheetError("That is not a Google Sheet link. It starts with "
                         "https://docs.google.com/spreadsheets/d/")
    return found.group(1)


def check_key(data: bytes) -> str:
    """The robot's email address, if this is a service account key."""
    try:
        key = json.loads(data)
        if key["type"] == "service_account" and key["private_key"]:
            return key["client_email"]
    except (ValueError, KeyError, TypeError):
        pass
    raise SheetError("That is not a service account key. It is the .json file Google "
                     "downloads when you choose Add key > Create new key > JSON.")


def _session(key_path):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    return AuthorizedSession(Credentials.from_service_account_file(str(key_path), scopes=SCOPES))


def read_sheet(link: str, key_path, session=None) -> tuple[bytes, bytes]:
    """The Campaigns and Results tabs as CSV, ready for the engine."""
    spreadsheet = sheet_id(link)
    if not key_path.exists():
        raise SheetError("Google access is not set up yet: add the key file.")
    email = check_key(key_path.read_bytes())
    from google.auth.exceptions import GoogleAuthError
    from requests import RequestException
    try:
        # Raw values: a date comes as a day number, so 3/1 can't be read as 1/3.
        reply = (session or _session(key_path)).get(URL.format(spreadsheet), timeout=20, params={
            "ranges": TABS, "valueRenderOption": "UNFORMATTED_VALUE",
            "dateTimeRenderOption": "SERIAL_NUMBER"})
    except (GoogleAuthError, RequestException, ValueError) as e:
        raise SheetError(f"Could not reach Google ({type(e).__name__}). Check the internet "
                         "connection, or whether the key was deleted.") from e
    if reply.status_code != 200:
        raise SheetError(_explain(reply, email))
    campaigns, results = (r.get("values", []) for r in reply.json()["valueRanges"])
    return to_csv(campaigns), to_csv(results)


def _explain(reply, email: str) -> str:
    try:
        message = reply.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = ""
    if reply.status_code == 403 and "disabled" in message:
        return "The Google Sheets API is not switched on in your Google Cloud project yet."
    if reply.status_code == 403:
        return f"The sheet is not shared with the app yet. Share it with {email} as Viewer."
    if reply.status_code == 404:
        return "Google can't find that sheet. Check the link."
    if reply.status_code == 400 and "range" in message:
        return "The sheet needs one tab named Campaigns and one named Results."
    return f"Google answered with error {reply.status_code}. {message}".strip()


def to_csv(rows: list[list]) -> bytes:
    header = next((r for r in rows if r and r[0] == "Campaign ID"), [])
    dates = {i for i, name in enumerate(header) if name in DATES}
    out = io.StringIO()
    writer = csv.writer(out)
    for row in rows:
        writer.writerow([_day(v) if i in dates else v for i, v in enumerate(row)])
    return out.getvalue().encode("utf-8")


def _day(value):
    """Google counts days from 30 December 1899. Dates typed as text are left alone."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (date(1899, 12, 30) + timedelta(days=int(value))).isoformat()
    return value
