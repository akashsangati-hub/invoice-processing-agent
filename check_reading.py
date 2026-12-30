"""Runs every sample email through Gemini and compares the result with data/expected.csv."""
import pandas as pd

from extract import read_invoice, triage
from inbox import from_folder

expected = pd.read_csv("data/expected.csv", dtype=str, keep_default_na=False).set_index("subject")
failed = 0

for mail in from_folder():
    want = expected.loc[mail.subject]
    result = triage(mail)
    got = {"category": result.category}
    if result.category == "invoice" and result.invoice_files:
        inv = read_invoice(mail.pdfs[result.invoice_files[0]])
        got |= {
            "invoice_number": inv.invoice_number or "",
            "invoice_date": inv.invoice_date or "",
            "po_number": inv.po_number or "",
            "net": "" if inv.net is None else f"{inv.net:.2f}",
            "total": "" if inv.total is None else f"{inv.total:.2f}",
        }
    fields = ["category"]
    if want["category"] == "invoice":
        fields += ["invoice_number", "invoice_date", "po_number", "net", "total"]
    wrong = [f"{f}: expected {want[f]!r}, got {got.get(f, '')!r}" for f in fields if got.get(f, "") != want[f]]
    failed += bool(wrong)
    print(f"{'FAIL' if wrong else 'ok  '}  {mail.subject}\n      {result.category}: {result.reason}")
    for w in wrong:
        print("      ->", w)

print(f"\n{len(expected) - failed} of {len(expected)} emails read correctly")
