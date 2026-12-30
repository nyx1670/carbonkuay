"""Attach, download and remove the bills kept with a month."""

from __future__ import annotations

import streamlit as st

import evidence_store


def render(workspace, user: str, period: str) -> None:
    st.caption("Bills, meter readings and receipts for this month. They are "
               "kept as a record; the figures are not read from them and "
               "attaching one does not verify anything.")
    # A new key after each save empties the upload box.
    round_key = f"ev_round:{period}"
    count = st.session_state.get(round_key, 0)
    files = st.file_uploader(
        "PDF, PNG or JPG, up to 10 MB each", type=["pdf", "png", "jpg", "jpeg"],
        accept_multiple_files=True, key=f"ev:{period}:{count}",
        max_upload_size=evidence_store.MAX_BYTES // 1024 // 1024)
    if files and st.button("Attach to this month", type="primary"):
        errors = []
        for uploaded in files:
            try:
                evidence_store.save(workspace, user, period, uploaded.name,
                                    uploaded.getvalue())
            except evidence_store.EvidenceError as exc:
                errors.append(str(exc))
        if errors:
            for error in errors:
                st.error(error)
        else:
            st.session_state[round_key] = count + 1
            st.rerun()

    if "ev_note" in st.session_state:
        st.warning(st.session_state.pop("ev_note"))
    kept = evidence_store.listing(workspace, user, period)
    if not kept:
        st.info("Nothing attached yet.")
    for item in kept:
        name_col, get_col, remove_col = st.columns([4, 1, 1])
        name_col.markdown(f"**{item['name']}** · {item['size'] / 1024:,.0f} KB")
        name_col.caption(f"SHA-256 {item['sha256'][:16]}…")
        get_col.download_button(
            "Download", key=f"evd:{period}:{item['name']}",
            data=evidence_store.read(workspace, user, period, item["name"]),
            file_name=item["name"])
        if remove_col.button("Remove", key=f"evr:{period}:{item['name']}"):
            evidence_store.delete(workspace, user, period, item["name"])
            _withdraw_claim(workspace, user, period)
            st.rerun()


def _withdraw_claim(workspace, user: str, period: str) -> None:
    """Buyers must not be told evidence is attached once the last file is gone."""
    months = workspace.list_periods(user)
    if period != months[-1] or evidence_store.listing(workspace, user, period):
        return
    reset = []
    for code in workspace.list_products(user):
        record = workspace.get_product(user, code)
        if record.review_status == "EVIDENCE_ATTACHED":
            record.review_status = "SELF_DECLARED"
            workspace.save_product(user, record)
            reset.append(code)
    if reset:
        st.session_state["ev_note"] = (
            f"No files are left for {period}, so {', '.join(reset)} now "
            "shows as self declared.")
