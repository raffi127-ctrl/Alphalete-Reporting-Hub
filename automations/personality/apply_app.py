"""The personality test as a web link, for front desk / admin applicants.

Live at lucyeco.streamlit.app/work-style-evaluation (one line in
streamlit_app.py). Applicants see "Work Style Evaluation", never "personality
test" (Megan 2027-01-01: they are not people we know or have hired).
One row of four words per screen, tap one, the next appears. Name and email
come last. The applicant sees "thank you" and NOT their score; we read it on
the "Admin Applicants" tab of AUTOMATION MASTER, and Lucy emails it to
Raf, Megan and Aisha (email_results.py).

The picks so far ride in the link (?a=0123...), one digit per row and nothing
personal, so a phone that locks mid-test picks up where it left off.

Run locally (saves to output/, never the sheet):
  PERSONALITY_LOCAL_ONLY=1 .venv/bin/streamlit run automations/personality/apply_app.py
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import streamlit as st

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from automations.personality import bot, front_desk as FD  # noqa: E402
from automations.shared import onboarding_ui as ui         # noqa: E402

st.set_page_config(page_title="Work Style Evaluation", page_icon="📝",
                   layout="centered")
st.markdown("""<style>
div[data-testid="stButton"] button {min-height: 3.6rem;}
/* applicants get no Fork / GitHub links to our code */
[data-testid="stToolbar"], header[data-testid="stHeader"] {display: none !important;}
div[data-testid="stMainBlockContainer"] {padding-top: 2rem;}
</style>""", unsafe_allow_html=True)

data, cfg = FD.load()
ROWS = data["rows"]


def picks() -> str:
    raw = str(st.query_params.get("a", ""))
    return raw[:len(ROWS)] if re.fullmatch(r"[0-3]*", raw) else ""


def tap(n, digit):
    """Only counts for the row on screen, so a double-tap can't answer the
    next row by accident."""
    p = picks()
    if len(p) == n - 1:
        st.query_params["a"] = p + digit


def back():
    st.query_params["a"] = picks()[:-1]


def question(p):
    n = len(p) + 1
    row = ROWS[n - 1]
    if n == 1:
        st.write("Four words at a time. Tap the **one** that sounds most like "
                 "you. Go with your gut, there are no wrong answers. It takes "
                 "about 5 minutes.")
    elif row.get("section") != ROWS[n - 2].get("section"):
        st.info("Halfway there! These next ones are weaknesses. Everyone has "
                "some, so just be honest.")
    st.progress((n - 1) / len(ROWS), text="{} of {}".format(n, len(ROWS)))
    for t in bot._order(n):
        word, means = FD.shown(row, t, cfg)
        st.button("**{}**: {}".format(word, means) if means else
                  "**{}**".format(word), key="q{}_{}".format(n, t),
                  on_click=tap, args=(n, str(bot.TYPES.index(t))),
                  use_container_width=True)
    if p:
        st.button("← Back", key="back{}".format(n), on_click=back,
                  type="tertiary")


def finish(p):
    st.progress(1.0, text="All {} done!".format(len(ROWS)))
    st.write("Last step: tell us who you are, then tap **Send**.")
    with st.form("who"):
        name = st.text_input("First and last name", max_chars=80)
        email = st.text_input("Email you applied with", max_chars=120)
        phone = st.text_input("Phone number", max_chars=30)
        sent = st.form_submit_button("Send", type="primary",
                                     use_container_width=True)
    st.button("← Back", key="back_end", on_click=back, type="tertiary")
    if not sent:
        return
    name, email = " ".join(name.split()), email.strip()
    if not name:
        st.error("Please type your name.")
        return
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        st.error("Please check your email address.")
        return
    if len(re.sub(r"\D", "", phone)) < 10:
        st.error("Please type your full phone number.")
        return
    try:
        row = FD.sheet_row(data, cfg, name, email, phone.strip(), p)
        if os.environ.get("PERSONALITY_LOCAL_ONLY") == "1":
            FD.save_local(row, cfg)
        else:
            gc, diag = ui.build_gs_client("PERSONALITY_LOCAL_ONLY")
            if gc is None:
                raise RuntimeError(diag["error"] or "no Sheets login")
            FD.save(gc, row, cfg)
    except Exception as e:  # noqa: BLE001 — never thank them for a lost test
        print("[personality] APPLICANT SAVE FAILED: {}: {}".format(
            type(e).__name__, e), flush=True)
        st.error("That didn't send. Your answers are still here, so please "
                 "wait a minute and tap Send again.")
        return
    st.session_state["sent"] = True
    st.query_params.clear()
    st.rerun()


st.caption("Alphalete Marketing")
st.title("Work Style Evaluation")
if st.session_state.get("sent"):
    st.success("Thank you! Your answers were sent to our team.")
    st.write("You're all done and can close this page.")
elif len(picks()) < len(ROWS):
    question(picks())
else:
    finish(picks())
