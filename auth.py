"""A simple sign-in, shown before anything else. Each decision is saved with the reviewer's name.

The password is the APP_PASSWORD secret. If it isn't set, nobody can sign in, which is the safe way to fail.
"""
import hmac
import os
import time

import streamlit as st

# For the demo, the sign-in page shows the password. Change to False to hide it.
SHOW_PASSWORD = True


def user():
    """The signed-in reviewer's name, or None. Streamlit keeps this separately for each visitor."""
    return st.session_state.get("reviewer")


def allowed(action):
    """Use before anything that changes data. Shows a message and returns False if not signed in."""
    if user():
        return True
    st.info(f"Sign in to {action}. Use the Sign in page at the top.", icon=":material/lock:")
    return False


def page():
    if user():
        st.title("Signed in")
        st.write(f"You're signed in as **{user()}**. Your name is saved with every decision you make.")
        if st.button("Sign out"):
            del st.session_state["reviewer"]
            st.rerun()
        return

    st.title("CRC Services invoice agent")
    st.write("It reads incoming invoices, checks them against purchase orders, and approves, rejects or asks a person. Sign in to start.")
    correct = os.getenv("APP_PASSWORD", "")
    if not correct:
        st.warning("Sign-in isn't set up yet. Add APP_PASSWORD to the app's secrets.")
        return
    if SHOW_PASSWORD:
        st.info(f"This is a demo with made-up data. The password is `{correct}`", icon=":material/key:", width=420)
    with st.form("sign_in", width=420):
        name = st.text_input("Your name", max_chars=40).strip()
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            if not name:
                st.error("Enter your name, so your decisions can be recorded.")
            elif hmac.compare_digest(password.encode(), correct.encode()):
                st.session_state["reviewer"] = name
                st.rerun()
            else:
                time.sleep(1)                    # slows down anyone guessing
                st.error("That password isn't right.")
