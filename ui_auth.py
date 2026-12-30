"""
Streamlit glue for auth.py -- the login gate every page calls.

WHY THE GATE GOES ON EVERY PAGE
-------------------------------
Streamlit's multipage routing is just URLs. Someone who knows the app
exists can open /Emission_Calculation directly without ever seeing app.py,
so gating only the home page gates nothing. Put this at the top of every
page, immediately after st.set_page_config:

    from ui_auth import require_login, render_sidebar_account
    user = require_login()
    render_sidebar_account()

`require_login()` renders the sign-in form and calls st.stop() when nobody
is signed in, so no page content below it ever executes.

SIGNUP IS DELIBERATELY NOT OPEN
-------------------------------
The form offers account creation ONLY when no account exists yet, to
bootstrap a fresh install. After that, accounts are made from the terminal
(`python3 auth.py add-user <name>`). An open signup form on a public
Streamlit URL means anyone who finds the link can create an account and
start entering data -- which is worse than having no login at all, because
it looks protected.

See auth.py's module docstring for why none of this is production security.
"""

from __future__ import annotations

import streamlit as st

from auth import AuthError, UserStore

__all__ = [
    "SESSION_USER_KEY",
    "SESSION_NAME_KEY",
    "LOGIN_DISABLED",
    "current_user",
    "require_login",
    "render_sidebar_account",
    "logout",
]

SESSION_USER_KEY = "auth_user"
SESSION_NAME_KEY = "auth_display_name"

# Sign-in is switched off for now. Every visitor is the same guest and
# shares one workspace. Set to False to bring the sign-in form back.
LOGIN_DISABLED = True
GUEST_USER = "guest"
GUEST_NAME = "Guest"


@st.cache_resource
def _user_store() -> UserStore:
    """One UserStore per server process. Reads hit disk each call anyway."""
    return UserStore()


def current_user() -> str | None:
    """The signed-in username, or None."""
    return st.session_state.get(SESSION_USER_KEY)


def logout() -> None:
    for key in (SESSION_USER_KEY, SESSION_NAME_KEY):
        st.session_state.pop(key, None)


def _render_login_form(store: UserStore) -> None:
    st.markdown("### Sign in")
    with st.form("carbonlitmus_login", clear_on_submit=False):
        username = st.text_input("Username", autocomplete="username")
        password = st.text_input(
            "Password", type="password", autocomplete="current-password"
        )
        submitted = st.form_submit_button("Sign in", use_container_width=True)

    if submitted:
        try:
            user = store.authenticate(username, password)
        except AuthError as exc:
            st.error(str(exc))
            return
        st.session_state[SESSION_USER_KEY] = user.username
        st.session_state[SESSION_NAME_KEY] = user.display_name
        st.rerun()


def _render_bootstrap_form(store: UserStore) -> None:
    st.markdown("### Create the first account")
    st.caption(
        "No account exists yet. Create one to get started — after this, "
        "further accounts are added from the terminal with "
        "`python3 auth.py add-user <name>`."
    )
    with st.form("carbonlitmus_bootstrap", clear_on_submit=False):
        username = st.text_input("Username")
        display_name = st.text_input("Display name (optional)")
        password = st.text_input("Password", type="password")
        confirm = st.text_input("Confirm password", type="password")
        submitted = st.form_submit_button("Create account", use_container_width=True)

    if submitted:
        if password != confirm:
            st.error("Passwords do not match.")
            return
        try:
            user = store.create_user(username, password, display_name)
        except AuthError as exc:
            st.error(str(exc))
            return
        st.session_state[SESSION_USER_KEY] = user.username
        st.session_state[SESSION_NAME_KEY] = user.display_name
        st.rerun()


def require_login(*, heading: str = "Carbon Litmus") -> str:
    """Return the signed-in username, or render the form and stop the page.

    Nothing after this call runs for a signed-out visitor, because st.stop()
    halts the script.
    """
    user = current_user()
    if user:
        return user

    if LOGIN_DISABLED:
        st.session_state[SESSION_USER_KEY] = GUEST_USER
        st.session_state[SESSION_NAME_KEY] = GUEST_NAME
        return GUEST_USER

    store = _user_store()

    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.markdown(f"## {heading}")
        if store.is_empty():
            _render_bootstrap_form(store)
        else:
            _render_login_form(store)
        st.caption(
            "Development sign-in. Data is stored locally on this machine and "
            "is not encrypted — do not enter real supplier data yet."
        )

    st.stop()
    return ""  # unreachable; keeps type checkers happy


def render_sidebar_account() -> None:
    """Who is signed in, plus a sign-out button. Call after require_login()."""
    if LOGIN_DISABLED:
        # The sidebar only held the account controls, so hide it entirely.
        st.markdown(
            '<style>[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], '
            '[data-testid="stExpandSidebarButton"] { display: none !important; }</style>',
            unsafe_allow_html=True,
        )
        return
    user = current_user()
    if not user:
        return
    display = st.session_state.get(SESSION_NAME_KEY, user)
    with st.sidebar:
        st.caption(f"Signed in as **{display}**")
        if st.button("Sign out", use_container_width=True, key="carbonlitmus_signout"):
            logout()
            st.rerun()
        st.divider()
