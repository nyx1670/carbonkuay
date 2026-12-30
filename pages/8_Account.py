"""
Carbon Litmus — Account

Sign in, sign out, and (on a fresh install) create the first account.

WHY THIS PAGE EXISTS SEPARATELY
-------------------------------
ui_auth.require_login() renders a sign-in form inline on whichever page
needs it, which is the right behaviour for a gate. But a gate is invisible
until you happen to land on a gated page — there was nowhere to go and
simply sign in. This page is that destination, and the navbar links to it.

Signing in here puts the user in session_state, so every gated page in the
app sees it immediately.

SIGNUP IS STILL NOT OPEN
------------------------
Account creation appears only while no account exists, to bootstrap a new
install. After that, accounts are created from the terminal:

    python3 auth.py add-user <name>

An open signup form on a public Streamlit URL would let anyone with the
link create an account and start entering data, which is worse than having
no login at all because it looks protected.

See auth.py for why none of this is production authentication.
"""

from __future__ import annotations

import streamlit as st

from auth import AuthError, UserStore
from ui_auth import (
    LOGIN_DISABLED,
    SESSION_NAME_KEY,
    SESSION_USER_KEY,
    current_user,
    logout,
)
from ui_common import inject_global_styles, render_navbar

st.set_page_config(
    page_title="Carbon Litmus – Account",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=True)
render_navbar()

if LOGIN_DISABLED:
    st.title("Account")
    st.info("Sign-in is turned off for now.")
    st.stop()

store = UserStore()
user = current_user()

_, middle, _ = st.columns([1, 2, 1])

with middle:
    st.title("Account")

    # -----------------------------------------------------------------
    # Already signed in
    # -----------------------------------------------------------------
    if user:
        display = st.session_state.get(SESSION_NAME_KEY, user)
        st.success(f"Signed in as **{display}**")

        st.markdown("#### Where to go next")
        st.page_link("pages/1_Emission_Calculation.py",
                     label="Carbon Footprint Management — enter your month")
        st.page_link("pages/6_Monthly_Report.py", label="Monthly Report — run the numbers")
        st.page_link("pages/7_Carbon_Link.py", label="Carbon Link — compare suppliers")

        st.divider()

        with st.expander("Change password"):
            with st.form("change_password"):
                current = st.text_input("Current password", type="password")
                new = st.text_input("New password", type="password")
                confirm = st.text_input("Confirm new password", type="password")
                changed = st.form_submit_button("Update password")
            if changed:
                if new != confirm:
                    st.error("The new passwords do not match.")
                else:
                    try:
                        store.authenticate(user, current)
                        store.set_password(user, new)
                    except AuthError as exc:
                        st.error(str(exc))
                    else:
                        st.success("Password updated.")

        if st.button("Sign out", use_container_width=True):
            logout()
            st.rerun()

    # -----------------------------------------------------------------
    # First run: no account exists yet
    # -----------------------------------------------------------------
    elif store.is_empty():
        st.markdown("#### Create the first account")
        st.caption(
            "No account exists yet. Create one to get started — after this, "
            "further accounts are added from the terminal with "
            "`python3 auth.py add-user <name>`."
        )
        with st.form("bootstrap"):
            username = st.text_input("Username")
            display_name = st.text_input("Display name (optional)")
            password = st.text_input("Password", type="password")
            confirm = st.text_input("Confirm password", type="password")
            created = st.form_submit_button("Create account", use_container_width=True)

        if created:
            if password != confirm:
                st.error("Passwords do not match.")
            else:
                try:
                    account = store.create_user(username, password, display_name)
                except AuthError as exc:
                    st.error(str(exc))
                else:
                    st.session_state[SESSION_USER_KEY] = account.username
                    st.session_state[SESSION_NAME_KEY] = account.display_name
                    st.rerun()

    # -----------------------------------------------------------------
    # Sign in
    # -----------------------------------------------------------------
    else:
        st.markdown("#### Sign in")
        with st.form("signin"):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input(
                "Password", type="password", autocomplete="current-password"
            )
            submitted = st.form_submit_button("Sign in", use_container_width=True)

        if submitted:
            try:
                account = store.authenticate(username, password)
            except AuthError as exc:
                st.error(str(exc))
            else:
                st.session_state[SESSION_USER_KEY] = account.username
                st.session_state[SESSION_NAME_KEY] = account.display_name
                st.rerun()

        st.caption(
            "Need an account? Ask whoever runs this instance to create one "
            "with `python3 auth.py add-user <name>`."
        )

    st.divider()
    st.caption(
        "Development sign-in. Data is stored locally and is not encrypted, "
        "and there is no rate limiting or second factor — do not enter real "
        "supplier data yet."
    )
