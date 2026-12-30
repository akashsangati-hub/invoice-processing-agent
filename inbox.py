"""Gets emails into the agent, from a folder of .eml files or a live Gmail inbox.

Both sources return the same Email object, so nothing downstream cares which was used.
"""
import email
import hashlib
import imaplib
import os
from dataclasses import dataclass, field
from email import policy
from pathlib import Path


@dataclass
class Email:
    id: str            # used to avoid processing the same email twice
    sender: str
    subject: str
    date: str
    body: str
    pdfs: dict[str, bytes] = field(default_factory=dict)  # filename -> file contents


def parse_email(raw: bytes) -> Email:
    msg = email.message_from_bytes(raw, policy=policy.default)
    body = msg.get_body(preferencelist=("plain", "html"))
    pdfs = {}
    for i, part in enumerate(msg.iter_attachments(), 1):
        name = part.get_filename() or f"attachment_{i}.pdf"
        if part.get_content_type() == "application/pdf" or name.lower().endswith(".pdf"):
            if name in pdfs:                      # two attachments can share a name
                name = f"{i}_{name}"
            pdfs[name] = part.get_payload(decode=True) or b""
    return Email(
        id=str(msg["Message-ID"] or hashlib.sha256(raw).hexdigest()).strip(),
        sender=str(msg["From"] or ""),
        subject=str(msg["Subject"] or ""),
        date=str(msg["Date"] or ""),
        body=body.get_content().strip() if body else "",
        pdfs=pdfs,
    )


def from_folder(folder="data/inbox") -> list[Email]:
    return [parse_email(p.read_bytes()) for p in sorted(Path(folder).glob("*.eml"))]


def from_gmail(limit=10) -> list[Email]:
    """Newest unread emails. PEEK leaves them unread, so track Email.id to skip repeats."""
    with imaplib.IMAP4_SSL("imap.gmail.com") as box:
        box.login(os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"])
        box.select("INBOX", readonly=True)
        _, found = box.search(None, "UNSEEN")
        emails = []
        for num in found[0].split()[-limit:]:
            _, parts = box.fetch(num, "(BODY.PEEK[])")
            emails.append(parse_email(parts[0][1]))
        return emails
