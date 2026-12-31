"""The agent: takes one email through every stage and saves the result.

process() is a generator. It yields a Stage each time something starts or finishes,
which is how the screen can show the run live.
"""
import time
from dataclasses import dataclass, field

from google.genai import errors

import db
import rules
from extract import Invoice, read_invoice, triage


# Streamlit icons shown next to each check
MARK = {"pass": ":green[:material/check_circle:]", "warn": ":orange[:material/error:]", "fail": ":red[:material/cancel:]"}


@dataclass
class Stage:
    title: str
    done: bool = False
    status: str = "pass"                            # pass, warn or fail
    lines: list = field(default_factory=list)       # what to show under the title
    run_id: int = None                              # set on the last stage


def judge(inv: Invoice, ignore_run=None):
    """Runs every rule. Yields (title, checks) per step, then the finished result as a dict."""
    case = rules.Case(inv, db.load_vendors(), db.load_pos(), db.load_ledger(ignore_run))
    checks = []
    for title, functions in rules.STEPS:
        step = [check for function in functions for check in function(case)]
        checks += step
        yield title, step
    decision, reason = rules.decide(checks)
    yield "result", {
        "vendor_id": None if case.vendor is None else case.vendor["vendor_id"],
        "vendor": inv.vendor_name, "invoice_number": inv.invoice_number, "invoice_date": inv.invoice_date,
        # Save the PO as our system writes it, so "5001" still counts towards PO-5001
        "po_number": inv.po_number if case.po is None else case.po["po_number"], "net": inv.net, "invoice": inv.model_dump_json(),
        "agent_decision": decision, "decision": decision, "reason": reason,
        "next_step": rules.next_step(case, checks, decision), "reply": rules.draft_reply(case, checks),
        "suggested_po": case.suggested_po, "checks": [vars(c) for c in checks],
    }


def worst(checks):
    statuses = [c.status for c in checks]
    return "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"


def process(mail):
    start = time.time()
    base = {"email_id": mail.id, "sender": mail.sender, "subject": mail.subject}

    # Stage 1: is it an invoice?
    yield Stage("Sort the email")
    sorted_as = triage(mail)
    files = sorted_as.invoice_files
    if sorted_as.category == "invoice" and not files and len(mail.pdfs) == 1:
        files = list(mail.pdfs)
    yield Stage("Sort the email", True, "pass",
                [f"**{sorted_as.category.replace('_', ' ').capitalize()}.** {sorted_as.reason}"])

    if sorted_as.category != "invoice":
        todo = {"payment_query": "Pass to the AP team to answer.",
                "statement": "File it. Nothing to pay."}.get(sorted_as.category, "No action needed.")
        run_id = db.save({**base, "category": sorted_as.category, "agent_decision": "skip", "decision": "skip",
                          "reason": sorted_as.reason, "next_step": todo, "seconds": time.time() - start})
        yield Stage("Decide", True, "pass", ["Not an invoice, so nothing to pay.", todo], run_id)
        return

    if not files:
        run_id = db.save({**base, "category": "invoice", "agent_decision": "review", "decision": "review",
                          "reason": "Looks like an invoice, but there's no PDF to read.",
                          "next_step": "Ask the vendor to send the invoice as a PDF.", "seconds": time.time() - start})
        yield Stage("Decide", True, "warn", ["Looks like an invoice, but there's no PDF to read."], run_id)
        return

    # An email can carry several invoices. Each one gets its own run.
    for name in files:
        tag = f" ({name})" if len(files) > 1 else ""
        pdf = mail.pdfs[name]

        yield Stage("Read the invoice" + tag)
        try:
            inv = read_invoice(pdf)
        except errors.ClientError as e:
            if e.code != 400 or "api key" in str(e).lower():
                raise                                # a setup problem, not a problem with this PDF
            run_id = db.save({**base, "category": "invoice", "file": name, "pdf": pdf,
                              "agent_decision": "review", "decision": "review",
                              "reason": "The PDF couldn't be opened. It may be damaged or password protected.",
                              "next_step": "Ask the vendor to send it again.", "seconds": time.time() - start})
            yield Stage("Read the invoice" + tag, True, "warn", ["The PDF couldn't be opened."], run_id)
            continue
        show = lambda x: "*not found*" if x in (None, "") else rules.money(x) if isinstance(x, float) else str(x)
        yield Stage("Read the invoice" + tag, True, "pass", [
            f"Vendor: {show(inv.vendor_name)}", f"Invoice number: {show(inv.invoice_number)}",
            f"Date: {show(inv.invoice_date)}", f"PO number: {show(inv.po_number)}",
            f"Before tax: {show(inv.net)} | Total: {show(inv.total)}"])

        for title, out in judge(inv):
            if title != "result":
                yield Stage(title + tag, True, worst(out), [f"{MARK[c.status]} **{c.name}:** {c.detail}" for c in out])
        run_id = db.save({**base, "category": "invoice", "file": name, "pdf": pdf, **out, "seconds": time.time() - start})
        yield Stage("Decide" + tag, True, {"approve": "pass", "review": "warn", "reject": "fail"}[out["decision"]],
                    [out["reason"], f"**Next step:** {out['next_step']}"], run_id)


def confirm_po(run_id, po_number, reviewer):
    """A person picked the PO, so run all the rules again with it filled in."""
    run = db.get(run_id)
    inv = Invoice.model_validate_json(run["invoice"])
    inv.po_number = po_number
    *_, (_, result) = judge(inv, ignore_run=run_id)
    result.pop("agent_decision")                     # keep the agent's original answer on record
    if result["decision"] != "review":               # confirming the PO settled it, so this person decided
        result["reviewer"] = reviewer
    db.update(run_id, **result, reviewer_note=f"{po_number} confirmed by {reviewer}.")
    return result["decision"]
