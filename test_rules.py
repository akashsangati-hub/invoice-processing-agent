"""Tests the rules without using Gemini. Run: python test_rules.py"""
import pandas as pd

import rules
from extract import Invoice, LineItem

vendors = pd.read_csv("data/vendors.csv")
pos = pd.read_csv("data/purchase_orders.csv")
ledger = pd.read_csv("data/past_invoices.csv")


def run(vendor, number, date, po, net, past=ledger, **extra):
    fields = dict(vendor_name=vendor, invoice_number=number, invoice_date=date, po_number=po, currency="USD",
                  line_items=[], subtotal=net, tax=round(net * 0.1, 2), total=round(net * 1.1, 2))
    case = rules.Case(Invoice(**{**fields, **extra}), vendors, pos, past)
    checks = [c for _, functions in rules.STEPS for f in functions for c in f(case)]
    return rules.decide(checks)


BL, D = "Brightline Office Supplies", "2026-12-15"
PIN = "Pinnacle IT Services"
MONTHLY = pd.concat([ledger, pd.DataFrame([["JAN-2026", "V006", "PO-5007", "2026-01-31", 500.0, "paid"]], columns=ledger.columns)])
TESTS = [  # name, expected decision, result, word expected in the reason
    ("clean invoice", "approve", run(BL, "BL-8841", D, "PO-5001", 4800), "Within"),
    ("1.2% over", "approve", run("Corvus Logistics", "CL/26/0977", D, "PO-5002", 3036), "tolerance"),
    ("exactly 2% over", "approve", run("Corvus Logistics", "C1", D, "PO-5002", 3060), "tolerance"),
    ("just past 2% over", "review", run("Corvus Logistics", "C1", D, "PO-5002", 3061), "over the PO"),
    ("split PO overrun", "review", run("Meridian Facilities Group", "MFG-2275", D, "PO-5003", 2000), "5.0% over"),
    ("split PO that fits", "approve", run("Meridian Facilities Group", "MFG-2275", D, "PO-5003", 1500), "Within"),
    ("disguised duplicate", "reject", run("Tessel Print Co", "1042", "2026-12-01", "PO-5004", 1250), "INV-1042"),
    ("monthly bill, next month", "review", run(PIN, "FEB-2026", "2026-02-28", "PO-5007", 500, MONTHLY), "regular bill"),
    ("monthly bill sent twice", "reject", run(PIN, "JAN-2026", "2026-01-31", "PO-5007", 500, MONTHLY), "JAN-2026"),
    ("same bill, new date", "reject", run(PIN, "jan 2026", "2026-02-28", "PO-5007", 500, MONTHLY), "JAN-2026"),
    ("same number, new amount", "review", run("Tessel Print", "1042", D, "PO-5004", 900), "correction"),
    ("no PO printed", "review", run("Oakridge Catering", "OC-317", D, None, 1860), "PO-5005"),
    ("no invoice number", "review", run("Pinnacle IT Services", None, D, "PO-5007", 6200), "invoice number"),
    ("suspended vendor", "reject", run("Larkspur Media", "L1", D, "PO-5001", 100), "suspended"),
    ("unknown vendor", "review", run("Quick Cash Partners", "Q1", D, "PO-5001", 100), "not on the approved"),
    ("another vendor's PO", "review", run(BL, "BL-9", D, "PO-5002", 100), "different vendor"),
    ("PO doesn't exist", "review", run(BL, "BL-9", D, "PO-9999", 100), "doesn't exist"),
    ("PO written as 5001", "approve", run(BL, "BL-9", D, "5001", 100), "Within"),
    ("sums don't add up", "review", run(BL, "BL-9", D, "PO-5001", 100, total=150), "subtotal plus tax"),
    ("line items don't add up", "review", run(BL, "BL-9", D, "PO-5001", 100, line_items=[LineItem(description="x", amount=90)]), "line items"),
    ("wrong currency", "review", run(BL, "BL-9", D, "PO-5001", 100, currency="EUR"), "EUR"),
]
bad = 0
for name, want, (got, reason), word in TESTS:
    ok = got == want and word in reason
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:26} {got:8} {reason}")
print(f"\n{len(TESTS) - bad} of {len(TESTS)} tests passed")
raise SystemExit(bad > 0)
