"""The decision. Plain Python and pandas, with no AI, so the same invoice always gets the same answer.

Each check_ function looks at one thing and returns Check results:
    pass = fine      warn = a person must look      fail = don't pay
Then decide() applies one simple rule: any fail -> reject, else any warn -> review, else approve.
"""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

import pandas as pd

# ---- Assumptions you can change ----
TOLERANCE_PCT = 0.02      # an invoice may take a PO up to 2% over...
TOLERANCE_MAX = 5000.00   # ...but never by more than ₹5,000, so 2% of a huge PO isn't waved through
CURRENCY = "INR"          # all POs are in this currency
ROUNDING = 0.05           # ignore differences of a few cents


@dataclass
class Check:
    name: str
    status: str           # "pass", "warn" or "fail"
    detail: str           # one sentence a non-technical reader understands


@dataclass
class Case:
    """Everything known about one invoice while it is being checked."""
    inv: object                            # the Invoice read by Gemini
    vendors: pd.DataFrame
    pos: pd.DataFrame
    ledger: pd.DataFrame                   # past invoices, including earlier runs
    vendor: Optional[pd.Series] = None     # filled in by check_vendor
    po: Optional[pd.Series] = None         # filled in by check_po
    suggested_po: Optional[str] = None     # best guess when no PO is printed


def money(x):
    """Rupees with Indian commas: 100000 -> ₹1,00,000.00"""
    whole, paise = f"{abs(x):.2f}".split(".")
    start, last3 = whole[:-3], whole[-3:]
    start = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", start)      # commas every two digits before the last three
    return f"{'-' if x < 0 else ''}₹{start + ',' if start else ''}{last3}.{paise}"


# ---------------- 1. Is the invoice complete, and does it add up? ----------------
def check_details(case):
    inv, out = case.inv, []

    labels = {"vendor_name": "vendor name", "invoice_number": "invoice number",
              "invoice_date": "invoice date", "total": "total"}
    missing = [label for field, label in labels.items() if getattr(inv, field) in (None, "")]
    if missing:
        out.append(Check("Required details", "warn", f"Missing from the invoice: {', '.join(missing)}."))
    else:
        out.append(Check("Required details", "pass", "Vendor, invoice number, date and total are all there."))

    problems = []
    amounts = [item.amount for item in inv.line_items]
    if amounts and None not in amounts and inv.subtotal is not None:
        if abs(sum(amounts) - inv.subtotal) > ROUNDING:
            problems.append(f"line items add up to {money(sum(amounts))}, not {money(inv.subtotal)}")
    if None not in (inv.subtotal, inv.tax, inv.total):
        if abs(inv.subtotal + inv.tax - inv.total) > ROUNDING:
            problems.append(f"subtotal plus tax is {money(inv.subtotal + inv.tax)}, not {money(inv.total)}")
    if inv.net is None:
        problems.append("the amount before tax can't be worked out")
    elif inv.net <= 0:
        problems.append("the amount isn't positive, so this may be a credit note")
    if inv.currency and inv.currency.upper() != CURRENCY:
        problems.append(f"it is in {inv.currency}, but our POs are in {CURRENCY}")

    if problems:
        out.append(Check("Amounts", "warn", "Problem with the amounts: " + "; ".join(problems) + "."))
    else:
        out.append(Check("Amounts", "pass", f"The figures add up: {money(inv.net)} before tax."))
    return out


# ---------------- 2. Do we know this vendor? ----------------
def clean_name(name):
    """'Furniture Pro Ltd.' -> 'furniture pro', so small differences in a name don't matter."""
    words = re.sub(r"[^a-z0-9 ]", " ", str(name).lower()).split()
    return " ".join(w for w in words if w not in {"ltd", "limited", "inc", "llc", "co", "company", "corp"})


def check_vendor(case):
    name = case.inv.vendor_name
    if not name:
        return [Check("Vendor", "warn", "No vendor name to look up.")]
    scores = case.vendors["vendor_name"].map(
        lambda v: SequenceMatcher(None, clean_name(v), clean_name(name)).ratio())
    if scores.max() < 0.85:
        return [Check("Vendor", "warn", f"{name} is not on the approved vendor list.")]
    case.vendor = case.vendors.loc[scores.idxmax()]
    if case.vendor["status"] != "approved":
        return [Check("Vendor", "fail", f"{case.vendor['vendor_name']} is {case.vendor['status']}, so it can't be paid.")]
    return [Check("Vendor", "pass", f"{case.vendor['vendor_name']} is an approved vendor.")]


# ---------------- 3. Have we seen this invoice before? ----------------
def number_key(number):
    """'INV-1042', 'inv 1042' and '1042' all become '1042'."""
    text = re.sub(r"[^A-Z0-9]", "", str(number or "").upper())
    digits = re.sub(r"[A-Z]", "", text).lstrip("0")
    return digits or text


def full_number(number):
    """'inv 1042' and 'INV-1042' are the same. 'JAN-2026' and 'FEB-2026' are not."""
    return re.sub(r"[^A-Z0-9]", "", str(number or "").upper())


def check_duplicate(case):
    inv = case.inv
    if case.vendor is None:
        return [Check("Duplicate", "warn", "Can't check for duplicates without a known vendor.")]
    past = case.ledger[case.ledger["vendor_id"] == case.vendor["vendor_id"]]
    same_amount = (past["net_amount"] - (inv.net or 0)).abs() <= ROUNDING
    same_date = past["invoice_date"] == inv.invoice_date
    if inv.invoice_number:
        same_number = past["invoice_number"].map(number_key) == number_key(inv.invoice_number)
        identical = past["invoice_number"].map(full_number) == full_number(inv.invoice_number)
    else:
        same_number = identical = pd.Series(False, index=past.index)

    # Certain repeat: same amount and digits, plus the same date or an identical number.
    hit = past[same_number & same_amount & (same_date | identical)]
    if len(hit):
        old = hit.iloc[0]
        return [Check("Duplicate", "fail", f"Already received as {old['invoice_number']} ({old['status']}): "
                      f"same vendor, same number once prefixes are ignored, same amount of {money(old['net_amount'])}.")]
    # Only the digits match. 'JAN-2026' and 'FEB-2026' could be a monthly bill, so a person decides.
    hit = past[same_number & same_amount]
    if len(hit):
        old = hit.iloc[0]
        return [Check("Duplicate", "warn", f"Similar to {old['invoice_number']} ({old['status']}): same digits and amount, "
                      f"but dated {inv.invoice_date or 'unknown'} instead of {old['invoice_date']}. "
                      "It could be a regular bill or a repeat.")]
    hit = past[same_number]
    if len(hit):
        return [Check("Duplicate", "warn", f"Invoice number matches {hit.iloc[0]['invoice_number']}, "
                      f"but that one was for {money(hit.iloc[0]['net_amount'])}. It may be a correction.")]
    hit = past[same_amount & same_date]
    if len(hit):
        return [Check("Duplicate", "warn", f"Same vendor, amount and date as {hit.iloc[0]['invoice_number'] or 'an earlier invoice'}, "
                      "but a different number.")]
    return [Check("Duplicate", "pass", f"Not a repeat. Past invoices compared from this vendor: {len(past)}.")]


# ---------------- 4. Which PO is it for, and is there enough left on it? ----------------
def already_invoiced(case, po_number):
    """Total billed so far. Invoices still in review don't count until someone approves them."""
    rows = case.ledger[(case.ledger["po_number"] == po_number) & (case.ledger["status"] != "in review")]
    return float(rows["net_amount"].sum())


def suggest_po(case):
    """No PO printed: pick the vendor's open PO whose remaining balance is closest to this invoice."""
    if case.vendor is None or not case.inv.net:
        return None
    mine = case.pos[(case.pos["vendor_id"] == case.vendor["vendor_id"]) & (case.pos["status"] == "open")]
    if mine.empty:
        return None
    remaining = mine["net_amount"] - mine["po_number"].map(lambda p: already_invoiced(case, p))
    return mine.loc[(remaining - case.inv.net).abs().idxmin()]


def check_po(case):
    inv = case.inv
    if not inv.po_number:
        guess = suggest_po(case)
        if guess is None:
            return [Check("PO match", "warn", "No PO number on the invoice, and no open PO for this vendor.")]
        case.suggested_po = guess["po_number"]
        return [Check("PO match", "warn", f"No PO number on the invoice. Closest match is {guess['po_number']} "
                      f"({guess['description']}, {money(guess['net_amount'])}). A person needs to confirm it.")]

    key = lambda s: re.sub(r"[^A-Z0-9]", "", str(s).upper()).removeprefix("PO")
    found = case.pos[case.pos["po_number"].map(key) == key(inv.po_number)]
    if found.empty:
        return [Check("PO match", "warn", f"{inv.po_number} doesn't exist in our system.")]
    po = found.iloc[0]
    if case.vendor is not None and po["vendor_id"] != case.vendor["vendor_id"]:
        return [Check("PO match", "warn", f"{po['po_number']} belongs to a different vendor.")]
    if po["status"] != "open":
        return [Check("PO match", "warn", f"{po['po_number']} is {po['status']}.")]
    case.po = po
    return [Check("PO match", "pass", f"Matches {po['po_number']}: {po['description']}.")]


def check_balance(case):
    if case.po is None or case.inv.net is None:
        return [Check("PO balance", "warn", "Can't check the balance until the PO and amount are confirmed.")]
    limit = float(case.po["net_amount"])
    before = already_invoiced(case, case.po["po_number"])
    after = before + case.inv.net
    over = after - limit
    allowed = min(limit * TOLERANCE_PCT, TOLERANCE_MAX)
    sums = f"{money(before)} billed before + {money(case.inv.net)} now = {money(after)}, against a PO of {money(limit)}"
    if over <= ROUNDING:
        return [Check("PO balance", "pass", f"Within the PO: {sums}.")]
    if over <= allowed + ROUNDING:
        return [Check("PO balance", "pass", f"{over / limit:.1%} over, inside the tolerance: {sums}.")]
    return [Check("PO balance", "warn", f"{over / limit:.1%} over the PO: {sums}.")]


# The order matters: later checks use the vendor and PO found by earlier ones.
STEPS = [
    ("Check the details", [check_details, check_vendor]),
    ("Look for duplicates", [check_duplicate]),
    ("Match the purchase order", [check_po, check_balance]),
]


# ---------------- 5. The decision ----------------
def decide(checks):
    """Returns (decision, reason)."""
    for status, decision in (("fail", "reject"), ("warn", "review")):
        hits = [c for c in checks if c.status == status]
        if hits:
            return decision, hits[0].detail
    return "approve", "All checks passed. " + checks[-1].detail


def next_step(case, checks, decision):
    bad = {c.name: c for c in checks if c.status != "pass"}
    if decision == "approve":
        return "Schedule for payment."
    if decision == "reject" and "Vendor" in bad:
        return "Do not pay. Ask procurement why this vendor is suspended."
    if decision == "reject":
        return "Do not pay. Let the vendor know why."
    if "Required details" in bad:
        return "Ask the vendor for a corrected invoice."
    if "Duplicate" in bad:
        return "Compare it with the earlier invoice before paying."
    if "Vendor" in bad:
        return "Set the vendor up through onboarding before paying."
    if "PO match" in bad:
        return f"Confirm that {case.suggested_po} is the right PO." if case.suggested_po else "Find the right PO with the buyer."
    if "PO balance" in bad:
        return "Ask the PO owner to approve the extra amount or raise the PO."
    return "Check the amounts with the vendor."


def draft_reply(case, checks):
    """A reply for a person to check and send. Only written when the vendor has to do something."""
    bad = {c.name: c.detail for c in checks if c.status != "pass"}
    ref = f"invoice {case.inv.invoice_number}" if case.inv.invoice_number else "your recent invoice"
    if "Duplicate" in bad and bad["Duplicate"].startswith("Already received"):
        ask = ("It looks like a copy of one we already have, so we won't process it again. "
               "If it's for something new, please send it with a new invoice number.")
    elif "Required details" in bad:
        ask = f"We can't process it yet. {bad['Required details']} Please send a corrected copy."
    elif "Amounts" in bad:
        ask = f"We can't process it yet. {bad['Amounts']} Please check it and send a corrected copy."
    else:
        return ""
    return f"Hello,\n\nThank you for sending {ref}. {ask}\n\nKind regards,\nAccounts Payable, CRC Services"
