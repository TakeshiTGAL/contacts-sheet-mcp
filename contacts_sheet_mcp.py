"""MCP server with two tools: search a contact sheet, add one contact. No edit, no delete."""
from __future__ import annotations

import csv
import os
import re
import threading
import unicodedata
from pathlib import Path

from mcp.server.fastmcp import FastMCP

COLUMNS = ["name", "email", "company"]
MAX_LEN = 200
MAX_RESULTS = 20
EMAIL = re.compile(r"[^@\s<>()\[\],;:\"]+@[^@\s<>()\[\],;:\"]+\.[^@\s<>()\[\],;:\"]+")
_lock = threading.Lock()


def _to_rows(table: list[list[str]]) -> list[dict]:
    header = table[0] if table else []
    if header[: len(COLUMNS)] != COLUMNS:
        raise ValueError(f"The first three columns must be: {', '.join(COLUMNS)}. Found: {', '.join(header) or 'nothing'}")
    return [dict(zip(COLUMNS, r + [""] * len(COLUMNS))) for r in table[1:] if any(r)]


class CsvStore:
    def __init__(self, path: str):
        self.path = Path(path)

    def rows(self) -> list[dict]:
        try:
            # utf-8-sig also reads the "CSV UTF-8" files that Excel saves.
            with self.path.open(newline="", encoding="utf-8-sig") as f:
                return _to_rows(list(csv.reader(f, strict=True)))
        except UnicodeDecodeError:
            raise ValueError("The CSV is not UTF-8. Save it again as CSV UTF-8.") from None
        except csv.Error:
            raise ValueError("The CSV has a broken quote or line. Fix it first. Nothing was written.") from None
        except OSError as e:
            raise ValueError(f"The CSV could not be read: {e.strerror}.") from None

    def append(self, row: list[str]) -> None:
        data = self.path.read_bytes()
        try:
            with self.path.open("a", newline="", encoding="utf-8") as f:
                if data and not data.endswith(b"\n"):
                    f.write("\n")
                csv.writer(f, lineterminator="\n").writerow(row)
        except OSError as e:
            raise ValueError(f"The CSV could not be written: {e.strerror}.") from None


class GoogleStore:
    """One worksheet, opened with a service account that is shared on that sheet only."""

    def __init__(self, worksheet):
        self.ws = worksheet

    @classmethod
    def open(cls, key_file: str, sheet_id: str) -> "GoogleStore":
        try:
            import gspread
        except ImportError:
            raise RuntimeError('Google Sheets support is not installed. Run: pip install -e ".[google]"') from None
        try:
            client = gspread.service_account(filename=key_file)
        except (OSError, ValueError):
            raise RuntimeError("The service account key could not be read. Check GOOGLE_SERVICE_ACCOUNT_FILE.") from None
        return cls(client.open_by_key(sheet_id).sheet1)

    def rows(self) -> list[dict]:
        return _to_rows(self.ws.get_all_values())

    def append(self, row: list[str]) -> None:
        self.ws.append_row(row, value_input_option="RAW")  # RAW: stored as text, never run as a formula


def open_store():
    sheet_id = os.environ.get("CONTACTS_SHEET_ID")
    if sheet_id:
        key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
        if not key_file:
            raise RuntimeError("Set GOOGLE_SERVICE_ACCOUNT_FILE to the path of the service account key.")
        return GoogleStore.open(key_file, sheet_id)
    path = os.environ.get("CONTACTS_CSV")
    if not path:
        raise RuntimeError("Set CONTACTS_CSV to a CSV file, or CONTACTS_SHEET_ID to a Google Sheet.")
    return CsvStore(path)


def _clean(label: str, value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError(f"{label} is empty.")
    if len(value) > MAX_LEN:
        raise ValueError(f"{label} is longer than {MAX_LEN} characters.")
    if any(unicodedata.category(c) == "Cc" for c in value):
        raise ValueError(f"{label} contains a control character.")
    # Look past invisible characters and treat full-width signs like the plain ones.
    visible = "".join(c for c in value if unicodedata.category(c) != "Cf")
    first = unicodedata.normalize("NFKC", visible)[:1]
    if not visible.strip():
        raise ValueError(f"{label} is empty.")
    if first in "=+-@":
        raise ValueError(f"{label} starts with '{first}', which a spreadsheet can run as a formula.")
    return value


def search(store, query: str) -> dict:
    q = query.strip().casefold()
    if not q:
        raise ValueError("query is empty.")
    hits = [r for r in store.rows() if any(q in r[c].casefold() for c in COLUMNS)]
    return {"total": len(hits), "contacts": hits[:MAX_RESULTS]}


def add(store, name: str, email: str, company: str) -> dict:
    row = [_clean("name", name), _clean("email", email).lower(), _clean("company", company)]
    if not EMAIL.fullmatch(row[1]) or any(unicodedata.category(c) == "Cf" for c in row[1]):
        raise ValueError("email is not a valid address.")
    with _lock:
        for r in store.rows():
            if r["email"].strip().lower() == row[1]:
                return {"added": False, "reason": "This email is already in the sheet.", "contact": r}
        store.append(row)
    return {"added": True, "contact": dict(zip(COLUMNS, row))}


mcp = FastMCP("contacts-sheet")


@mcp.tool()
def search_contacts(query: str) -> dict:
    """Find contacts whose name, email, or company contains the query. Returns up to 20 and the total."""
    return search(open_store(), query)


@mcp.tool()
def add_contact(name: str, email: str, company: str) -> dict:
    """Add one contact as a new row. If the email is already there, nothing is written."""
    return add(open_store(), name, email, company)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
