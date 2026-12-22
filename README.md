# contacts-sheet-mcp

Lets Claude look up a contact in your sheet and add a new one. It has two tools and no way to edit or delete a row.

![Six steps: list the tools, search, add a contact, refuse a duplicate, refuse a formula, search again](docs/demo.gif)

Recorded output from a real run of `demo.py`, drawn as slides ([42 second video](docs/demo.mp4)).

| Tool | What it does |
|---|---|
| `search_contacts` | Finds contacts by name, email, or company (up to 20, plus the total) |
| `add_contact` | Adds one row. If the email is already there, it writes nothing and shows the existing row |

Rules for a new row:

- Name, email and company are all required, up to 200 characters each. The email is saved in lower case.
- Text that a spreadsheet could run as a formula (starting with `=`, `+`, `-`, or `@`) is refused.
- If the sheet cannot be read safely, nothing is written and the error says what to fix.

## Install

    python3 -m venv .venv        # Python 3.10 or newer
    .venv/bin/pip install -e ".[test]"
    .venv/bin/python -m pytest
    .venv/bin/python demo.py

`demo.py` starts the server and calls both tools through the official MCP client, on a copy of the sample sheet.

## Connect it to Claude

It is a local stdio server. In an MCP client that reads a JSON config, the entry looks like this:

    {
      "mcpServers": {
        "contacts": {
          "command": "/full/path/.venv/bin/contacts-sheet-mcp",
          "env": { "CONTACTS_CSV": "/full/path/contacts.csv" }
        }
      }
    }

The first three columns of the sheet must be `name`, `email`, `company`. Extra columns after them are left alone. Save CSV files as UTF-8 (Excel: "CSV UTF-8").

## Use a Google Sheet

    .venv/bin/pip install -e ".[google]"

1. Create a service account and share only this one sheet with it.
2. Set `CONTACTS_SHEET_ID`, and set `GOOGLE_SERVICE_ACCOUNT_FILE` to the path of its key file. Keep the key out of the repo.

## What has been tested

- CSV: tested end to end through the official MCP client.
- Not yet tried from the Claude app itself.
- Google Sheets: tested against a stand-in for the Sheets client, not yet against a live sheet.
- Two servers writing to the same sheet at the same moment are not coordinated, so a duplicate could slip through.
