"""Sends the sample emails to an inbox, for the live demo. It is separate from the agent.

    python send_demo_emails.py ap.demo@gmail.com                  the 3 demo emails, pressing Enter before each
    python send_demo_emails.py ap.demo@gmail.com --emails 1 5 8   choose which ones, by number
    python send_demo_emails.py ap.demo@gmail.com --all --auto     all 10, without waiting for Enter
    python send_demo_emails.py --list                             show the numbers

It signs in to the Gmail account you send FROM. Set SENDER_ADDRESS and SENDER_APP_PASSWORD,
or leave them out and it will ask (the password stays hidden as you type).
"""
import argparse
import email
import getpass
import os
import smtplib
import sys
import time
from email import policy
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from pathlib import Path

FOLDER = Path(__file__).parent / "data" / "inbox"
DEMO = [1, 3, 4]          # clean invoice, split PO overrun, disguised duplicate


def load():
    """Number -> email, in filename order. '03_split_po_overrun.eml' is number 3."""
    files = sorted(FOLDER.glob("*.eml"))
    return {i: email.message_from_bytes(f.read_bytes(), policy=policy.default) for i, f in enumerate(files, 1)}


def readdress(msg, sender, to):
    """Keeps the subject, text and PDF, but gives the email real addresses and a new ID.

    The new ID matters: the agent skips any email whose ID it has already seen.
    """
    vendor = parseaddr(msg["From"])[0]
    for header in ("From", "To", "Date", "Message-ID"):
        del msg[header]
    msg["From"] = formataddr((f"{vendor} (demo)", sender))
    msg["To"] = to
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    return msg


def main():
    ap = argparse.ArgumentParser(description="Send the sample emails to an inbox.")
    ap.add_argument("to", nargs="?", help="the address the agent is watching")
    ap.add_argument("--emails", nargs="+", type=int, default=DEMO, metavar="N", help="which emails to send, by number")
    ap.add_argument("--all", action="store_true", help="send all of them")
    ap.add_argument("--auto", action="store_true", help="don't wait for Enter between emails")
    ap.add_argument("--list", action="store_true", help="show the emails and stop")
    args = ap.parse_args()

    mails = load()
    if not mails:
        sys.exit(f"No sample emails found in {FOLDER}")
    if args.list:
        for n, msg in mails.items():
            print(f"{n}  {msg['Subject']}")
        return
    if not args.to or "@" not in args.to:
        sys.exit("Add the address to send to, for example: python send_demo_emails.py ap.demo@gmail.com")
    chosen = list(mails) if args.all else args.emails
    unknown = [n for n in chosen if n not in mails]
    if unknown:
        sys.exit(f"There is no email number {unknown[0]}. Use --list to see them.")

    sender = os.getenv("SENDER_ADDRESS") or input("Send from (Gmail address): ").strip()
    password = os.getenv("SENDER_APP_PASSWORD") or getpass.getpass("App password (hidden): ")

    # Check the sign-in first, so a wrong password shows up before the demo starts
    def connect():
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30)
        server.login(sender, password.replace(" ", ""))
        return server

    try:
        connect().quit()
    except smtplib.SMTPAuthenticationError:
        sys.exit("Gmail refused the sign-in. Use a 16-letter app password, not your normal password.")
    except OSError as e:
        sys.exit(f"Couldn't reach Gmail: {e}")

    print(f"\nReady to send {len(chosen)} emails to {args.to}\n")
    for i, n in enumerate(chosen, 1):
        subject = mails[n]["Subject"]
        if not args.auto:
            input(f"[{i}/{len(chosen)}] Press Enter to send: {subject} ")
        elif i > 1:
            time.sleep(2)
        try:
            with connect() as server:              # a fresh connection, in case you talk for a while in between
                server.send_message(readdress(mails[n], sender, args.to))
        except (smtplib.SMTPException, OSError) as e:
            sys.exit(f"      Not sent: {e}")
        print(f"      Sent at {time.strftime('%H:%M:%S')}: {subject}\n")
    print("Done.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
