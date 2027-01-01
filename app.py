"""The screen. Run: python -m streamlit run app.py"""
import os

import pandas as pd
import pymupdf
import streamlit as st

import agent
import auth
import db
import inbox
import rules
import worker
from extract import Invoice

st.set_page_config(page_title="CRC Services invoice agent", page_icon=":material/receipt_long:", layout="wide")

# On Streamlit Cloud the keys live in "Secrets". On your computer they are environment variables.
try:
    for name in ("GEMINI_API_KEY", "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "APP_PASSWORD"):
        if name in st.secrets:
            os.environ[name] = st.secrets[name]
except FileNotFoundError:
    pass

DAILY_LIMIT = 150      # the link is public, so cap how many emails can be processed in a day
LOOK = {"approve": ("Approved", "green", ":material/check_circle:"),
        "review": ("Needs review", "orange", ":material/person_search:"),
        "reject": ("Rejected", "red", ":material/block:"),
        "skip": ("Not an invoice", "gray", ":material/mail:")}
ICON = agent.MARK
st.html("<style>.block-container{padding-top:4.5rem}</style>")     # less empty space at the top


def safe(text):
    """Stops Streamlit reading $ as a maths symbol."""
    return str(text).replace("$", "\\$")


def badge(decision):
    label, color, icon = LOOK[decision]
    st.badge(label, color=color, icon=icon)


# ---------------------------------------------------------------- one run in detail
def show_run(run_id):
    run = db.get(run_id)
    badge(run["decision"])
    st.subheader(safe(run["vendor"] or run["subject"]))
    st.write(safe(run["reason"]))
    if run["reviewer"]:
        st.markdown(f":material/person: **{LOOK[run['decision']][0]} by {safe(run['reviewer'])}.** "
                    f"The agent's own answer was: {LOOK[run['agent_decision']][0].lower()}.")
    if run["reviewer_note"]:
        st.caption(f"History: {safe(run['reviewer_note'])}")
    st.info(f"**Next step:** {safe(run['next_step'])}", icon=":material/arrow_forward:")

    if run["decision"] == "review":
        review_buttons(run)

    left, right = st.columns(2, gap="large")
    with left:
        if run["checks"]:
            st.markdown("**What the agent checked**")
            for c in run["checks"]:
                st.markdown(f"{ICON[c['status']]} **{c['name']}:** {safe(c['detail'])}")
        if run["invoice"]:
            inv = Invoice.model_validate_json(run["invoice"])
            st.markdown("**What it read**")
            rows = {"Invoice number": inv.invoice_number, "Date": inv.invoice_date, "PO number": inv.po_number,
                    "Before tax": inv.net and rules.money(inv.net), "Tax": inv.tax and rules.money(inv.tax),
                    "Total": inv.total and rules.money(inv.total)}
            st.dataframe(pd.DataFrame({"Field": rows.keys(), "Value": [str(v or "Not found") for v in rows.values()]}),
                         hide_index=True)
        if run["reply"]:
            st.markdown("**Draft reply to the vendor** (not sent)")
            st.text_area("Draft reply", run["reply"], height=210, label_visibility="collapsed", key=f"reply{run_id}")
    with right:
        st.caption(safe(f"From {run['sender'].split('<')[0].strip()} | {run['subject']}"))
        if run["pdf"]:
            try:
                page = pymupdf.open(stream=run["pdf"], filetype="pdf")[0]
                with st.container(border=True):
                    st.image(page.get_pixmap(dpi=110).tobytes("png"))
            except Exception:
                st.warning("This PDF can't be shown.")


def review_buttons(run):
    if not auth.allowed("approve or reject this invoice"):
        return
    run_id = run["id"]
    before = (run["reviewer_note"] or "") + " "         # keep earlier notes, such as who confirmed the PO

    # An invoice can only be approved against a real PO, so the money is always counted somewhere.
    has_po = any(c["name"] == "PO match" and c["status"] == "pass" for c in run["checks"])
    if not has_po:
        pos = db.load_pos()
        mine = pos[(pos["vendor_id"] == run["vendor_id"]) & (pos["status"] == "open")]
        if len(mine):
            options = mine["po_number"].tolist()
            text = {r.po_number: f"{r.po_number}: {r.description} ({rules.money(r.net_amount)})" for r in mine.itertuples()}
            first = options.index(run["suggested_po"]) if run["suggested_po"] in options else None
            choice = st.selectbox("Which PO is this for?", options, index=first, format_func=text.get,
                                  placeholder="Choose a PO", key=f"po{run_id}")
            if st.button("Confirm PO and check again", type="primary", disabled=choice is None, key=f"confirm{run_id}"):
                agent.confirm_po(run_id, choice, auth.user())
                st.rerun()
            st.caption("Approve is locked until a PO is confirmed.")
        else:
            st.caption("Approve is locked because there is no open PO for this vendor. Raise a PO first, or reject the invoice.")

    note = st.text_input("Reason for your decision", key=f"note{run_id}", placeholder="For the record")
    yes, no, _ = st.columns([1, 1, 3])
    if yes.button("Approve", disabled=not has_po, key=f"approve{run_id}", width="stretch"):
        db.update(run_id, decision="approve", reviewer=auth.user(), next_step="Schedule for payment.",
                  reviewer_note=f"{before}Approved by {auth.user()}. {note}".strip())
        st.rerun()
    if no.button("Reject", key=f"reject{run_id}", width="stretch"):
        db.update(run_id, decision="reject", reviewer=auth.user(), next_step="Do not pay.",
                  reviewer_note=f"{before}Rejected by {auth.user()}. {note}".strip())
        st.rerun()


# ---------------------------------------------------------------- page 1: inbox and live run
def start(mails):
    """Hands emails to the background worker."""
    today = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    if db.runs()["created"].str.startswith(today).sum() + len(mails) > DAILY_LIMIT:
        st.error("The daily limit for this demo has been reached. Please try again tomorrow.")
        return
    worker.add(mails)


def live_panel():
    """Draws the current batch, and redraws it every second while the worker is busy."""
    working = worker.busy()

    @st.fragment(run_every="1s" if working else None)
    def draw():
        jobs = list(worker.jobs)
        if working and not worker.busy():
            st.rerun(scope="app")                      # finished: refresh the whole page once
        if not jobs:
            with st.container(border=True):
                st.markdown("**Live run**")
                st.write("Pick an email to watch the agent work through it here, step by step.")
            return
        finished = sum(j.state == "done" for j in jobs)
        if len(jobs) > 1:
            st.progress(finished / len(jobs), text=f"{finished} of {len(jobs)} emails done")
        for job in jobs:
            if job.state == "waiting":
                continue
            if job.state == "done" and len(jobs) > 1:   # keep finished emails short
                for run_id in job.run_ids:
                    run = db.get(run_id)
                    with st.container(border=True):
                        badge(run["decision"])
                        st.markdown(f"**{safe(job.mail.subject)}**  \n{safe(run['reason'])}")
                continue
            st.markdown(f"**{safe(job.mail.subject)}**")
            for stage in list(job.stages):
                failed = stage.status == "fail" or (job.state == "failed" and not stage.done)
                state = "error" if failed else "complete" if stage.done else "running"
                text = "  \n".join(stage.lines) or (":gray[Stopped.]" if failed else ":gray[Working...]")
                # no "with" here: leaving a with-block would mark the step complete too early
                st.status(stage.title, type="step", state=state, expanded=True).markdown(safe(text))
            for run_id in job.run_ids:
                badge(db.get(run_id)["decision"])
            if job.state == "failed":
                st.error(f"{safe(job.error)} It's still in the inbox, so you can try again.")

    draw()


def progress_note(refresh=False):
    """A small line on the other pages, so you can see the agent is still working."""
    if not worker.busy():
        return

    @st.fragment(run_every="2s")
    def note():
        jobs = list(worker.jobs)
        finished = sum(j.state == "done" for j in jobs)
        last = st.session_state.get("last_finished")
        st.session_state["last_finished"] = finished
        if not worker.busy() or (refresh and last is not None and finished != last):
            st.rerun(scope="app")
        st.caption(f":material/sync: The agent is still working: {finished} of {len(jobs)} emails done.")

    note()


def inbox_page():
    st.title("Inbox")
    st.caption("CRC Services accounts payable. The agent sorts each email, reads any invoice, checks it against the PO and decides what to do.")
    left, right = st.columns([2, 3], gap="large")
    todo = []
    with left:
        source = st.segmented_control("Source", ["Sample emails", "Live Gmail", "Upload a PDF"], default="Sample emails",
                                      required=True, label_visibility="collapsed")
        mails = []
        if source == "Sample emails":
            mails = inbox.from_folder()
        elif source == "Live Gmail":
            mails = gmail_panel()
        else:
            up = st.file_uploader("Invoice PDF", type="pdf")
            if up:
                data = up.getvalue()
                mails = [inbox.Email(f"upload-{up.file_id}", "Manual upload", up.name, "", "Please process the attached.", {up.name: data})]

        seen = set(db.runs()["email_id"]) | {j.mail.id for j in worker.jobs if j.state in ("waiting", "running")}
        waiting = [m for m in mails if m.id not in seen]
        if waiting:
            if st.button(f"Process all {len(waiting)}" if len(waiting) > 1 else "Process", type="primary", width="stretch"):
                todo = waiting
            for m in waiting:
                with st.container(border=True):
                    text, btn = st.columns([4, 1], vertical_alignment="center")
                    text.markdown(f"**{safe(m.subject)}**  \n:gray[{safe(m.sender.split('<')[0].strip())}"
                                  f"{' | ' + str(len(m.pdfs)) + ' PDF' if m.pdfs else ''}]")
                    if btn.button("Run", key="run" + m.id, width="stretch"):
                        todo = [m]
            if source == "Live Gmail" and st.session_state.get("auto"):
                todo = [m for m in waiting if m.id not in worker.failed_ids]
        elif worker.busy():
            st.info("The agent is working. You can switch pages, and it will keep going.")
        elif source == "Sample emails":
            st.success("Every sample email has been processed.")
            if auth.allowed("reset the demo data") and st.button("Reset demo data", width="stretch"):
                db.reset()
                worker.clear()
                st.rerun()
        elif mails:
            st.success("Processed. See the result under All runs.")
    if todo:
        start(todo)
        if worker.busy():
            st.rerun()                                  # redraw so queued emails leave the list
    with right:
        live_panel()


def gmail_panel():
    if not auth.allowed("open the live Gmail inbox"):       # other people's emails shouldn't be public
        return []
    if not (os.getenv("GMAIL_ADDRESS") and os.getenv("GMAIL_APP_PASSWORD")):
        st.info("Gmail isn't connected yet. Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD to use it.")
        return []
    st.caption(f"Watching {os.environ['GMAIL_ADDRESS']}")
    st.toggle("Process new emails automatically", key="auto")

    def check():
        try:
            st.session_state["gmail"] = inbox.from_gmail()
        except Exception as e:
            st.error(f"Couldn't read Gmail: {safe(e)}")

    if st.button("Check inbox now", width="stretch") or "gmail" not in st.session_state:
        check()

    @st.fragment(run_every="30s")
    def poll():
        old = {m.id for m in st.session_state.get("gmail", [])}
        if st.session_state.get("polled"):              # skip the first draw, we just checked
            check()
            if {m.id for m in st.session_state.get("gmail", [])} - old:
                st.session_state["polled"] = False
                st.rerun(scope="app")
        st.session_state["polled"] = True

    if st.session_state.get("auto"):
        st.session_state["polled"] = False
        poll()
    return st.session_state.get("gmail", [])


# ---------------------------------------------------------------- page 2: dashboard
def dashboard_page():
    st.title("All runs")
    picked = [k for k in st.session_state if k.startswith("table") and st.session_state[k]["selection"]["rows"]]
    progress_note(refresh=not picked)                   # don't move rows while someone is reading one
    df = db.runs()
    if df.empty:
        st.info("Nothing yet. Process an email from the Inbox and it will show up here.")
        return
    bills = df[df["category"] == "invoice"]
    auto = ((bills["agent_decision"] == "approve").sum() / len(bills)) if len(bills) else 0
    a, b, c, d = st.columns(4)
    a.metric("Emails sorted", df["email_id"].nunique(), border=True)
    b.metric("Approved without a person", f"{auto:.0%}", border=True, help="Share of invoices the agent approved by itself")
    c.metric("Waiting for review", int((bills["decision"] == "review").sum()), border=True)
    d.metric("Payments stopped", rules.money(bills.loc[bills["decision"] == "reject", "net"].sum()), border=True,
             help="Before tax. Money that would have gone out if these had been paid")

    names = {k: v[0] for k, v in LOOK.items()}
    pick = st.pills("Status", list(names), format_func=names.get, selection_mode="multi", label_visibility="collapsed")
    view = df[df["decision"].isin(pick)] if pick else df
    table = pd.DataFrame({
        "Time (IST)": pd.to_datetime(view["created"]).dt.tz_convert("Asia/Kolkata").dt.strftime("%d %b, %I:%M %p"),
        "Status": view["decision"].map(names),
        "Decided by": view["reviewer"].fillna(view["decision"].map({"review": "Waiting"})).fillna("Agent"), "From": view["vendor"].fillna(view["sender"].str.split("<").str[0].str.strip()),
        "Subject": view["subject"], "Invoice": view["invoice_number"].fillna(""), "PO": view["po_number"].fillna(""),
        "Before tax": [rules.money(x) if pd.notna(x) else "" for x in view["net"]],
        "Why": view["reason"], "Seconds": view["seconds"]})
    colors = {"Approved": "#DDF3E4", "Needs review": "#FFEBD2", "Rejected": "#FBDDDD", "Not an invoice": "#ECEFED"}
    colored = table.style.map(lambda status: f"background-color: {colors[status]}; color: #1C2622", subset=["Status"])
    event = st.dataframe(colored, hide_index=True, on_select="rerun", selection_mode="single-row", key="table" + "".join(pick or []),
                         column_config={"Before tax": st.column_config.TextColumn(alignment="right"),
                                        "Seconds": st.column_config.NumberColumn(format="%.0f"),
                                        "Why": st.column_config.TextColumn(width="large")})
    rows = event.selection.rows
    if rows and rows[0] < len(view):
        st.divider()
        show_run(int(view.iloc[rows[0]]["id"]))
    else:
        st.caption("Select a row to see the full reasoning.")


# ---------------------------------------------------------------- page 3: review queue
def review_page():
    st.title("Needs review")
    progress_note()
    df = db.runs()
    df = df[df["decision"] == "review"]
    if df.empty:
        st.success("Nothing is waiting for a person.")
        return
    names = {int(r.id): f"{r.vendor or r.subject} | {rules.money(r.net) if pd.notna(r.net) else 'no amount'}" for r in df.itertuples()}
    left, right = st.columns([1, 3], gap="large")
    with left:
        chosen = st.radio(f"{len(names)} waiting", list(names), format_func=lambda i: safe(names[i]))
    with right:
        show_run(chosen)


# ---------------------------------------------------------------- page 4: the data and rules
def data_page():
    st.title("Rules and data")
    st.markdown(safe(f"""
- **Tolerance:** an invoice can take a PO up to {rules.TOLERANCE_PCT:.0%} over, and never more than {rules.money(rules.TOLERANCE_MAX)}.
- **Amounts** are compared before tax.
- **Any failed check** means reject. **Any warning** means a person decides. Otherwise the agent approves.
- **Gemini** sorts emails and reads PDFs. It never makes the payment decision.
"""))
    st.subheader("Purchase orders")
    pos, ledger = db.load_pos(), db.load_ledger()
    billed = ledger[ledger["status"] != "in review"].groupby("po_number")["net_amount"].sum()
    pos["billed"] = pos["po_number"].map(billed).fillna(0)
    pos["left"] = pos["net_amount"] - pos["billed"]
    amounts = ["net_amount", "billed", "left"]
    right = {c: st.column_config.TextColumn(alignment="right") for c in amounts}
    pos[amounts] = pos[amounts].apply(lambda column: column.map(rules.money))
    st.dataframe(pos, hide_index=True, column_config=right)
    st.subheader("Past invoices")
    ledger["net_amount"] = ledger["net_amount"].map(rules.money)
    st.dataframe(ledger, hide_index=True, column_config=right)
    st.subheader("Vendors")
    st.dataframe(db.load_vendors(), hide_index=True)
    if auth.allowed("reset the demo data") and st.button("Reset demo data", disabled=worker.busy(),
                                                         help="Clears all runs. The sample emails go back to the inbox."):
        db.reset()
        worker.clear()
        st.rerun()


runs = db.runs()
waiting = int((runs["decision"] == "review").sum())
pages = st.navigation([
    st.Page(inbox_page, title="Inbox", icon=":material/inbox:", default=True),
    st.Page(review_page, title=f"Needs review ({waiting})" if waiting else "Needs review", icon=":material/person_search:"),
    st.Page(dashboard_page, title="All runs", icon=":material/dashboard:"),
    st.Page(data_page, title="Rules and data", icon=":material/tune:"),
    st.Page(auth.page, title=auth.user() or "Sign in", icon=":material/account_circle:", url_path="account"),
], position="top" if auth.user() else "hidden")

# Until someone signs in, every page shows the sign-in form instead.
if auth.user():
    pages.run()
else:
    auth.page()
