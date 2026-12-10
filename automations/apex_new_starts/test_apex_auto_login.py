"""Lucy signs into Apex by herself on the office's own run -- and only there.

Megan, 2026-12-10: "shouldn't raf's eco machine auto login to apex since we
set up the authenticator". The PNL already did (icd_alerts.apex_login); the
New Starts -> Apex job waited for a person in a window nobody could see, so a
live run on Raf's MacBook could only ever end "nobody signed in".

No browser here: a fake page stands in, and apex_login is stubbed, so nothing
is opened and no login is read.
"""
from __future__ import annotations

import inspect

import pytest

from automations.apex_new_starts import apex as AX
from automations.apex_new_starts import eco_run
from automations.icd_alerts import apex_login as L

LOGIN_URL = "https://apex.herbjoyent.com/Identity/Account/Login?ReturnUrl=%2Froster"
LANDED = "https://apex.herbjoyent.com/Identity/Account/Manage/ChangePassword"


class _Page:
    def __init__(self, url):
        self.url = url

    def wait_for_timeout(self, ms):
        pass


class _Ctx:
    def __init__(self, page):
        self.pages = [page]


def _session(*, auto_login, visible=False, url=LOGIN_URL):
    s = AX.ApexSession(log=lambda *a: None, visible=visible,
                       auto_login=auto_login, login_timeout_s=0)
    s.page = _Page(url)
    s.ctx = _Ctx(s.page)
    return s


@pytest.fixture
def lucy(monkeypatch):
    """apex_login stubbed: a saved login, never stopped, sign-in recorded."""
    calls = []

    def sign_in(page, login, **kw):
        calls.append(login["username"])
        page.url = LANDED
        return True, "signed in"

    monkeypatch.setattr(L, "creds", lambda: {"username": "owner",
                                             "password": "x", "totp_key": "K"})
    monkeypatch.setattr(L, "stopped", lambda: False)
    monkeypatch.setattr(L, "mfa_on_but_bounced", lambda page: False)
    monkeypatch.setattr(L, "sign_in", sign_in)
    monkeypatch.setattr(L, "where", lambda page, limit=220: page.url)
    return calls


def test_the_office_run_signs_in_with_the_owners_authenticator(lucy):
    s = _session(auto_login=True)
    s.require_login()
    assert lucy == ["owner"]
    assert s.signed_in()


def test_a_run_nobody_turned_it_on_for_never_uses_the_saved_login(lucy):
    """A watched run on one of OUR machines must not sign into an owner's
    Apex with whatever login happens to be saved there."""
    s = _session(auto_login=False)
    with pytest.raises(AX.NotLoggedIn):
        s.require_login()
    assert lucy == []


def test_no_saved_login_in_a_hidden_window_says_so_at_once(lucy, monkeypatch):
    monkeypatch.setattr(L, "creds", lambda: {})
    s = _session(auto_login=True)
    s.login_timeout_s = 600          # would wait 10 minutes if it waited
    with pytest.raises(AX.NotLoggedIn) as e:
        s.require_login()
    assert "not set up" in str(e.value)
    assert lucy == []


def test_after_two_failed_tries_it_stops_instead_of_locking_the_owner_out(
        lucy, monkeypatch):
    monkeypatch.setattr(L, "stopped", lambda: True)
    s = _session(auto_login=True)
    with pytest.raises(AX.NotLoggedIn) as e:
        s.require_login()
    assert "failed tries" in str(e.value)
    assert lucy == []


def test_a_failed_sign_in_names_where_it_stopped(lucy, monkeypatch):
    monkeypatch.setattr(L, "sign_in",
                        lambda page, login, **kw: (False, "failed at code box"))
    s = _session(auto_login=True)
    with pytest.raises(AX.NotLoggedIn) as e:
        s.require_login()
    assert "code box" in str(e.value)


def test_a_session_from_before_2fa_signs_in_again(lucy, monkeypatch):
    again = []
    monkeypatch.setattr(L, "mfa_on_but_bounced", lambda page: True)

    def sign_in_again(page, login, **kw):
        again.append(1)
        page.url = LANDED
        return True, "signed in"

    monkeypatch.setattr(L, "sign_in_again", sign_in_again)
    s = _session(auto_login=True)
    s.require_login()
    assert again == [1] and lucy == []


def test_already_signed_in_is_left_alone(lucy):
    s = _session(auto_login=True, url="https://apex.herbjoyent.com/roster")
    s.require_login()
    assert lucy == []


def test_every_apex_window_the_office_run_opens_signs_itself_in():
    src = inspect.getsource(eco_run)
    opened = src.count("apex.ApexSession(")
    assert opened >= 2
    assert src.count("auto_login=True") == opened, (
        "an eco_run Apex window without auto_login waits for a person "
        "nobody can see")


def test_the_watched_runs_never_turn_it_on():
    from automations.apex_new_starts import run, supervised
    for mod in (run, supervised):
        assert "auto_login" not in inspect.getsource(mod), mod.__name__
