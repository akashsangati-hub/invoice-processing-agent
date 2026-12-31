"""Remembers every run in a small SQLite file, and loads the vendor, PO and invoice data."""
import json
import sqlite3
from datetime import datetime, timezone

import pandas as pd

DB = "agent.db"


def connect():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY, created TEXT, email_id TEXT, sender TEXT, subject TEXT, category TEXT,
        file TEXT, vendor_id TEXT, vendor TEXT, invoice_number TEXT, invoice_date TEXT, po_number TEXT, net REAL,
        agent_decision TEXT, decision TEXT, reason TEXT, next_step TEXT, reply TEXT, suggested_po TEXT,
        invoice TEXT, checks TEXT, seconds REAL, reviewer_note TEXT, pdf BLOB, reviewer TEXT)""")
    # A database made by an earlier version won't have the newest column, so add it
    if "reviewer" not in [c["name"] for c in con.execute("PRAGMA table_info(runs)")]:
        con.execute("ALTER TABLE runs ADD COLUMN reviewer TEXT")
    return con


def save(run: dict) -> int:
    run = {"created": datetime.now(timezone.utc).isoformat(timespec="seconds"), **run}
    run["checks"] = json.dumps(run.get("checks", []))
    names = ", ".join(run)
    marks = ", ".join("?" * len(run))
    con = connect()
    with con:
        new_id = con.execute(f"INSERT INTO runs ({names}) VALUES ({marks})", list(run.values())).lastrowid
    con.close()
    return new_id


def update(run_id, **changes):
    if "checks" in changes:
        changes["checks"] = json.dumps(changes["checks"])
    con = connect()
    with con:
        con.execute(f"UPDATE runs SET {', '.join(k + ' = ?' for k in changes)} WHERE id = ?",
                    [*changes.values(), run_id])
    con.close()


def runs() -> pd.DataFrame:
    """All runs, newest first, without the PDFs so it stays fast."""
    con = connect()
    df = pd.read_sql("SELECT * FROM runs ORDER BY id DESC", con)
    con.close()
    return df.drop(columns="pdf")


def get(run_id) -> dict:
    con = connect()
    row = dict(con.execute("SELECT * FROM runs WHERE id = ?", (int(run_id),)).fetchone())
    con.close()
    row["checks"] = json.loads(row["checks"])
    return row


def reset():
    con = connect()
    with con:
        con.execute("DELETE FROM runs")
    con.close()


def load_vendors():
    return pd.read_csv("data/vendors.csv")


def load_pos():
    return pd.read_csv("data/purchase_orders.csv")


def load_ledger(ignore_run=None):
    """Past invoices from the CSV, plus everything this agent has approved or is holding for review."""
    past = pd.read_csv("data/past_invoices.csv")
    mine = runs()
    mine = mine[(mine["category"] == "invoice") & mine["decision"].isin(["approve", "review"]) & mine["net"].notna()]
    if ignore_run is not None:
        mine = mine[mine["id"] != ignore_run]
    if mine.empty:
        return past
    mine = mine.assign(net_amount=mine["net"], status=mine["decision"].map({"approve": "approved", "review": "in review"}))
    return pd.concat([past, mine[past.columns]], ignore_index=True)
