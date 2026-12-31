"""Builds the fictional test data. Safe to re-run: it overwrites its own files."""
import io
import random
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
import pymupdf
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

D = Path("data")
(D / "inbox").mkdir(parents=True, exist_ok=True)
(D / "pdfs").mkdir(exist_ok=True)
BUYER = "CRC Services"
W, H = A4
m = lambda x: f"${x:,.2f}"

# ---------- reference data. PO amounts are before tax. ----------
pd.DataFrame([
    ("V001", "Furniture Pro", "billing@furniturepro.example", "approved"),
    ("V002", "Blue Darty", "accounts@bluedarty.example", "approved"),
    ("V003", "Shakti Facilities Group", "ar@shaktifacilities.example", "approved"),
    ("V004", "Karuturi Stationary", "hello@karuturi.example", "approved"),
    ("V005", "Aditya Caterers", "office@adityacaterers.example", "approved"),
    ("V006", "TCX IT Services", "finance@tcxit.example", "approved"),
    ("V007", "DoPY Media", "billing@dopymedia.example", "suspended"),
], columns=["vendor_id", "vendor_name", "email", "status"]).to_csv(D / "vendors.csv", index=False)

pd.DataFrame([
    ("PO-5001", "V001", "Office chairs and monitor arms", 4800.00, "2026-11-20", "open"),
    ("PO-5002", "V002", "Regional freight, December", 3000.00, "2026-11-25", "open"),
    ("PO-5003", "V003", "Warehouse maintenance, Q4", 10000.00, "2026-09-28", "open"),
    ("PO-5004", "V004", "Product brochures", 1250.00, "2026-11-10", "open"),
    ("PO-5005", "V005", "Year-end staff lunch", 1860.00, "2026-12-01", "open"),
    ("PO-5006", "V005", "Board meeting catering, Q1", 2400.00, "2026-12-08", "open"),
    ("PO-5007", "V006", "Network support, December", 6200.00, "2026-11-30", "open"),
    ("PO-5008", "V007", "Social media campaign, December", 3500.00, "2026-11-05", "open"),   # agreed before the suspension
], columns=["po_number", "vendor_id", "description", "net_amount", "po_date", "status"]
).to_csv(D / "purchase_orders.csv", index=False)

pd.DataFrame([
    ("SFG-2201", "V003", "PO-5003", "2026-10-31", 4500.00, "paid"),
    ("SFG-2238", "V003", "PO-5003", "2026-11-30", 4000.00, "paid"),
    ("INV-1042", "V004", "PO-5004", "2026-12-01", 1250.00, "paid"),
    ("FP-8790", "V001", "PO-4920", "2026-10-15", 960.00, "paid"),
], columns=["invoice_number", "vendor_id", "po_number", "invoice_date", "net_amount", "status"]
).to_csv(D / "past_invoices.csv", index=False)


# ---------- invoice layouts ----------
def pdf(draw):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    draw(c)
    c.save()
    return buf.getvalue()


def table(c, y, items, x=50, head=colors.HexColor("#444444")):
    c.setFillColor(head); c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y, "Description"); c.drawRightString(350, y, "Qty")
    c.drawRightString(440, y, "Unit price"); c.drawRightString(545, y, "Amount")
    c.setFillColor(colors.black); c.line(x, y - 5, 545, y - 5); c.setFont("Helvetica", 10)
    for d, q, p in items:
        y -= 22
        c.drawString(x, y, d); c.drawRightString(350, y, str(q))
        c.drawRightString(440, y, m(p)); c.drawRightString(545, y, m(q * p))
    return y - 12


def modern(vendor, meta, items, tax_rate=0.10, color="#1F4E79"):
    """Coloured banner, itemised, tax shown separately."""
    net = sum(q * p for _, q, p in items); tax = round(net * tax_rate, 2)
    def draw(c):
        c.setFillColor(colors.HexColor(color)); c.rect(0, H - 95, W, 95, fill=1, stroke=0)
        c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 20); c.drawString(50, H - 58, vendor)
        c.setFont("Helvetica", 13); c.drawRightString(545, H - 58, "INVOICE")
        c.setFillColor(colors.black); y = H - 130
        c.setFont("Helvetica-Bold", 9); c.drawString(50, y, "Bill to")
        c.setFont("Helvetica", 10); c.drawString(50, y - 15, BUYER)
        for k, v in meta:
            c.setFont("Helvetica-Bold", 9); c.drawRightString(430, y, k)
            c.setFont("Helvetica", 10); c.drawRightString(545, y, v); y -= 16
        y = table(c, H - 230, items); c.line(350, y, 545, y)
        for k, v, f in [("Subtotal", net, "Helvetica"), (f"Tax ({tax_rate:.0%})", tax, "Helvetica"),
                        ("Total due", net + tax, "Helvetica-Bold")]:
            y -= 18; c.setFont(f, 11); c.drawRightString(440, y, k); c.drawRightString(545, y, m(v))
        c.setFont("Helvetica", 9); c.drawString(50, 60, "Payment due within 30 days.")
    return pdf(draw)


def plain_letter(vendor, lines):
    """Typewriter style: no table, tax buried in a sentence."""
    def draw(c):
        c.setFont("Courier-Bold", 14); c.drawString(60, H - 70, vendor)
        c.setFont("Courier", 10.5); y = H - 110
        for ln in lines:
            c.drawString(60, y, ln); y -= 17
    return pdf(draw)


def scan(data, angle, seed):
    """Turns a clean PDF into a skewed, grainy, image-only page with no readable text layer."""
    pix = pymupdf.open(stream=data, filetype="pdf")[0].get_pixmap(dpi=150)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    img = img.rotate(angle, fillcolor=246, resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
    noise = Image.frombytes("L", img.size, random.Random(seed).randbytes(img.width * img.height))
    img = Image.blend(img, noise, 0.10)
    out = io.BytesIO(); img.save(out, "PDF", resolution=150, quality=70)
    return out.getvalue()


clean = modern("Furniture Pro",
    [("Invoice no.", "FP-8841"), ("Date", "15 Dec 2026"), ("PO number", "PO-5001")],
    [("Ergonomic office chair", 20, 180.0), ("Monitor arm", 12, 100.0)])
bundled = plain_letter("BLUE DARTY", [
    "Tax invoice BD/26/0977", "18 December 2026", "", f"To: {BUYER}", "Your order: PO-5002", "",
    "Regional freight services for December, all routes,", "including fuel adjustment.", "",
    "AMOUNT PAYABLE: USD 3,339.60", "(includes 10% sales tax of USD 303.60)", "", "Terms: 30 days net"])
split = modern("Shakti Facilities Group",
    [("Invoice no.", "SFG-2275"), ("Date", "20 Dec 2026"), ("PO number", "PO-5003")],
    [("Loading dock door repair", 1, 1400.0), ("Lighting replacement", 4, 150.0)], color="#2E6B4F")
duplicate = scan(modern("Karuturi Stationary",
    [("Invoice", "1042"), ("Date", "01 Dec 2026"), ("PO", "PO-5004")],
    [("Product brochures, A5 folded", 2500, 0.50)], color="#6B2E4F"), 1.4, 1)
no_po = scan(modern("Aditya Caterers",
    [("Invoice no.", "AC-317"), ("Date", "19 Dec 2026"), ("Customer no.", "CRC-88")],
    [("Year-end lunch, per guest", 60, 28.0), ("Serving staff", 3, 60.0)], color="#7A5A1E"), -1.8, 2)
no_number = modern("TCX IT Services",
    [("Date", "22 Dec 2026"), ("PO number", "PO-5007")],
    [("Network support, December", 1, 6200.0)], color="#333333")

suspended = modern("DoPY Media",
    [("Invoice no.", "DM-556"), ("Date", "21 Dec 2026"), ("PO number", "PO-5008")],
    [("Social media campaign, December", 1, 3500.0)], color="#4A3B8F")


def _statement(c):
    c.setFont("Helvetica-Bold", 16); c.drawString(50, H - 70, "Shakti Facilities Group")
    c.setFont("Helvetica", 12); c.drawString(50, H - 92, f"Statement of account: {BUYER}, 21 Dec 2026")
    y = H - 135; c.setFont("Helvetica", 10)
    for row in [("Invoice", "Date", "Total incl. tax", "Status"), ("SFG-2201", "31 Oct 2026", "$4,950.00", "Paid"),
                ("SFG-2238", "30 Nov 2026", "$4,400.00", "Paid"), ("SFG-2275", "20 Dec 2026", "$2,200.00", "Open")]:
        for x, v in zip((50, 170, 300, 430), row): c.drawString(x, y, v)
        y -= 20
    c.drawString(50, y - 15, "For your records only. This is not an invoice.")
statement = pdf(_statement)

# ---------- emails + expected results ----------
R = [  # file, sender, subject, body, attachment, pdf, category, inv no, date, po, net, total, decision, why
 ("01_clean", "Furniture Pro Billing <billing@furniturepro.example>", "Invoice FP-8841 for PO-5001", "Hi,\n\nPlease find our invoice attached.\n\nThanks,\nFurniture Pro",
  "FP-8841.pdf", clean, "invoice", "FP-8841", "2026-12-15", "PO-5001", "4800.00", "5280.00", "approve", "Exact match with the PO"),
 ("02_bundled_tax", "Blue Darty Accounts <accounts@bluedarty.example>", "December freight", "Attached as discussed. Regards, Blue Darty",
  "dec_freight.pdf", bundled, "invoice", "BD/26/0977", "2026-12-18", "PO-5002", "3036.00", "3339.60", "approve", "1.2% over the PO, inside the 2% tolerance"),
 ("03_split_po_overrun", "Shakti Accounts <ar@shaktifacilities.example>", "Invoice SFG-2275", "Hello, our latest invoice for the Q4 maintenance work is attached.",
  "SFG-2275.pdf", split, "invoice", "SFG-2275", "2026-12-20", "PO-5003", "2000.00", "2200.00", "review", "Brings the PO to $10,500 of $10,000 (5% over)"),
 ("04_disguised_duplicate", "Karuturi Stationary <hello@karuturi.example>", "Outstanding bill - please pay", "Hi, sending a scanned copy of our bill for the brochures.",
  "scan0007.pdf", duplicate, "invoice", "1042", "2026-12-01", "PO-5004", "1250.00", "1375.00", "reject", "Same vendor, amount and date as paid invoice INV-1042"),
 ("05_scan_no_po", "Aditya Caterers Office <office@adityacaterers.example>", "Catering bill", "Thanks for having us! Bill attached.",
  "IMG_2231.pdf", no_po, "invoice", "AC-317", "2026-12-19", "", "1860.00", "2046.00", "review", "No PO printed. PO-5005 is the likely match; a person confirms"),
 ("06_missing_number", "TCX Finance <finance@tcxit.example>", "December support", "Please process the attached for December support.",
  "december.pdf", no_number, "invoice", "", "2026-12-22", "PO-5007", "6200.00", "6820.00", "review", "No invoice number. Ask the vendor for a corrected copy"),
 ("07_statement", "Shakti Accounts <ar@shaktifacilities.example>", "Invoice statement December", "Please find your monthly invoice statement attached.",
  "invoices_december.pdf", statement, "statement", "", "", "", "", "", "skip", "Mentions invoices but isn't a new bill"),
 ("08_payment_query", "Blue Darty Accounts <accounts@bluedarty.example>", "Invoice BD/26/0912 - when will this be paid?", "Hi, could you tell me when invoice BD/26/0912 is due to be paid?",
  None, None, "payment_query", "", "", "", "", "", "skip", "A question for the AP team, with no bill attached"),
 ("09_newsletter", "Packaging Weekly <news@packweekly.example>", "5 trends in food packaging for 2027", "This week: compostable films, lighter glass and more.",
  None, None, "other", "", "", "", "", "", "skip", "Marketing email"),
 ("10_suspended_vendor", "DoPY Media Billing <billing@dopymedia.example>", "Invoice DM-556 for PO-5008", "Hello,\n\nOur December invoice is attached. Please pay this week.\n\nDoPY Media",
  "DM-556.pdf", suspended, "invoice", "DM-556", "2026-12-21", "PO-5008", "3500.00", "3850.00", "reject", "Everything matches, but the vendor is suspended"),
]
exp = []
for i, (f, snd, sub, body, name, data, *rest) in enumerate(R, 1):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = snd, "ap@crcservices.example", sub
    msg["Date"] = f"Wed, 23 Dec 2026 09:{i:02d}:00 +0000"; msg["Message-ID"] = f"<{f}@test.example>"
    msg.set_content(body)
    if data:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
        (D / "pdfs" / f"{f}.pdf").write_bytes(data)
    (D / "inbox" / f"{f}.eml").write_bytes(msg.as_bytes())
    exp.append([f + ".eml", sub, *rest])
pd.DataFrame(exp, columns=["file", "subject", "category", "invoice_number", "invoice_date", "po_number", "net",
    "total", "decision", "why"]).to_csv(D / "expected.csv", index=False)
print(f"Wrote {len(R)} emails, {sum(1 for r in R if r[5])} PDFs and 4 CSVs to {D}/")
