import asyncio
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import contacts_sheet_mcp as m

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sheet(tmp_path):
    return Path(shutil.copy(ROOT / "sample/contacts.csv", tmp_path / "c.csv"))


class FakeWorksheet:
    def __init__(self, table):
        self.table, self.options = table, []

    def get_all_values(self):
        return [list(r) for r in self.table]

    def append_row(self, row, value_input_option):
        self.options.append(value_input_option)
        self.table.append(row)


@pytest.fixture(params=["csv", "google"])
def store(request, sheet):
    if request.param == "csv":
        return m.CsvStore(str(sheet))
    return m.GoogleStore(FakeWorksheet([m.COLUMNS, ["Ada Moreno", "ada@example.com", "Northwind Demo"]]))


def test_search_and_add(store):
    before = len(store.rows())
    assert m.search(store, "NORTHWIND")["contacts"][0]["name"] == "Ada Moreno"
    assert m.search(store, "nobody") == {"total": 0, "contacts": []}
    assert m.add(store, "Dee Park", "Dee@Example.com", "Harbor, Demo")["added"]
    assert len(store.rows()) == before + 1
    assert m.search(store, "dee@example.com")["contacts"][0]["company"] == "Harbor, Demo"


def test_duplicate_email_writes_nothing(store):
    before = store.rows()
    assert m.add(store, "Other", " ADA@example.com ", "X")["added"] is False
    assert store.rows() == before


@pytest.mark.parametrize("field", ["name", "email", "company"])
@pytest.mark.parametrize("bad", ["=1+1", "+x", "-x", "@x", " =HYPERLINK(1)", "\u200b=1+1", "\uff1d1+1", "a\x00b", "\u200b", "", "x" * 201])
def test_bad_input_writes_nothing(store, field, bad):
    before = store.rows()
    with pytest.raises(ValueError):
        m.add(store, **{"name": "N", "email": "n@example.com", "company": "C", field: bad})
    assert store.rows() == before


def test_newline_cannot_make_a_second_row(store):
    before = len(store.rows())
    assert m.add(store, "Dee\nPark", "dee@example.com", "C")["contact"]["name"] == "Dee Park"
    assert len(store.rows()) == before + 1


@pytest.mark.parametrize("bad", ["plain", "a@b", "a b@example.com", "<ada@example.com>", "ada@example.com\u200b", "a@x.com,b@x.com"])
def test_bad_email_writes_nothing(store, bad):
    before = store.rows()
    with pytest.raises(ValueError, match="not a valid address"):
        m.add(store, "N", bad, "C")
    assert store.rows() == before


def test_names_with_joiners_and_accents_are_kept(store):
    name = "\u0639\u0644\u06cc\u200c\u0631\u0636\u0627 Zo\u00eb"
    assert m.add(store, name, "zoe@example.com", "C")["contact"]["name"] == name


def test_name_that_starts_with_an_accent_mark_is_kept(store):
    assert m.add(store, "\u00b4Abd", "abd@example.com", "C")["contact"]["name"] == "\u00b4Abd"


@pytest.mark.parametrize("content", [None, "not json"])
def test_bad_google_key_gives_a_clear_error_without_the_path(tmp_path, content):
    pytest.importorskip("gspread")
    key = tmp_path / "key.json"
    if content:
        key.write_text(content)
    with pytest.raises(RuntimeError, match="GOOGLE_SERVICE_ACCOUNT_FILE") as e:
        m.GoogleStore.open(str(key), "sheet")
    assert str(tmp_path) not in str(e.value)


def test_missing_google_package_says_how_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "gspread", None)
    with pytest.raises(RuntimeError, match="pip install"):
        m.GoogleStore.open("key.json", "sheet")


def test_duplicate_is_found_when_the_sheet_has_capitals():
    ws = FakeWorksheet([m.COLUMNS, ["Ada", " Ada@Example.com ", "C"]])
    assert m.add(m.GoogleStore(ws), "Ada", "ada@example.com", "C")["added"] is False
    assert len(ws.table) == 2


def test_search_limits_and_empty_query():
    ws = FakeWorksheet([m.COLUMNS] + [[f"P{i}", f"p{i}@example.com", "Big"] for i in range(25)])
    found = m.search(m.GoogleStore(ws), "big")
    assert found["total"] == 25 and len(found["contacts"]) == 20
    with pytest.raises(ValueError, match="query is empty"):
        m.search(m.GoogleStore(ws), "  ")


def test_google_header_is_checked_and_extra_columns_are_fine():
    with pytest.raises(ValueError, match="first three columns"):
        m.GoogleStore(FakeWorksheet([["email", "name", "company"]])).rows()
    assert m.GoogleStore(FakeWorksheet([m.COLUMNS + ["phone"], ["A", "a@example.com", "C", "1"]])).rows()[0]["name"] == "A"


def test_two_adds_at_once_write_one_row():
    class Slow(FakeWorksheet):
        def get_all_values(self):
            rows = super().get_all_values()
            time.sleep(0.05)
            return rows

    ws = Slow([m.COLUMNS])
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: m.add(m.GoogleStore(ws), "Dee", "dee@example.com", "C")["added"], range(4)))
    assert sum(results) == 1 and len(ws.table) == 2


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_excel_csv_utf8_works(tmp_path, newline):
    p = tmp_path / "excel.csv"
    p.write_bytes(b"\xef\xbb\xbf" + newline.join(["name,email,company", "Ada,ada@example.com,C", ""]).encode())
    store = m.CsvStore(str(p))
    assert m.search(store, "ada")["total"] == 1
    assert m.add(store, "Dee", "dee@example.com", "C")["added"]
    assert [r["name"] for r in store.rows()] == ["Ada", "Dee"]


@pytest.mark.parametrize("data, message", [
    (b'name,email,company\nAda,ada@example.com,"C\n', "broken quote"),
    ("name,email,company\n\u8a66\u9a13,t@example.com,C\n".encode("shift_jis"), "not UTF-8"),
    (None, "could not be read"),
])
def test_unreadable_csv_gives_a_clear_error_and_is_left_alone(tmp_path, data, message):
    p = tmp_path / "c.csv"
    if data is not None:
        p.write_bytes(data)
    with pytest.raises(ValueError, match=message):
        m.add(m.CsvStore(str(p)), "Dee", "dee@example.com", "C")
    assert (p.read_bytes() if p.exists() else None) == data


def test_missing_column_is_refused(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("name,email\nA,a@example.com\n")
    with pytest.raises(ValueError, match="first three columns must be"):
        m.add(m.CsvStore(str(p)), "N", "n@example.com", "C")


def test_no_final_newline(sheet):
    sheet.write_text(sheet.read_text().rstrip("\n"))
    m.add(m.CsvStore(str(sheet)), "Dee", "dee@example.com", "C")
    assert len(m.CsvStore(str(sheet)).rows()) == 4


def test_google_writes_raw():
    ws = FakeWorksheet([m.COLUMNS])
    m.add(m.GoogleStore(ws), "Dee", "dee@example.com", "C")
    assert ws.options == ["RAW"]


def test_real_client_sees_two_tools_only(sheet):
    async def go():
        p = StdioServerParameters(command=sys.executable, args=["-m", "contacts_sheet_mcp"], env={"CONTACTS_CSV": str(sheet)})
        async with stdio_client(p) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            names = sorted(t.name for t in (await s.list_tools()).tools)
            new = {"name": "Dee Park", "email": "dee@example.com", "company": "Harbor Demo"}
            first = await s.call_tool("add_contact", new)
            second = await s.call_tool("add_contact", new)
            found = await s.call_tool("search_contacts", {"query": "harbor"})
            return names, *(json.loads(x.content[0].text) for x in (first, second, found))

    names, first, second, found = asyncio.run(go())
    assert names == ["add_contact", "search_contacts"]
    assert first["added"] and not second["added"] and found["total"] == 2
