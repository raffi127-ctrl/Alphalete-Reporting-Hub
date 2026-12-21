"""calendar_starts: who is the same person on both calendars, and who gets a Yes (no browser)."""
from automations.second_round_report import calendar_starts as S


def _radio(k, value, label, checked=False, show=True):
    return {"k": k, "show": show, "cls": "saveShowUpBob", "name": "showUpBobN", "value": value, "label": label,
            "checked": checked, "vis": True, "off": False}


def _row(first="Ann", last="Lee", phone="(214) 555-0101", time="12/07/2026 10:30 AM", ticked=""):
    return {"n": 1, "cells": ["1", first, last, phone, time, ""], "fname": "", "lname": "", "mail": "",
            "radios": [_radio(0, "1", "Yes", ticked == "yes"), _radio(1, "2", "No", ticked == "no")], "links": [], "selects": []}


P = {"first": "ann", "last": "LEE", "phone": "2145550101", "email": "a@example.com", "key": "r1", "rownum": 2}


def test_the_same_person_needs_the_name_and_the_phone_or_email():
    assert S.same(P, _row()) == "sure"
    assert S.same(P, _row(phone="")) == "name"
    assert S.same(P, dict(_row(phone=""), mail="A@Example.com")) == "sure"
    assert S.same(P, _row(last="Leigh", phone="")) == ""
    assert S.same(P, _row(first="Bo", last="Leigh")) == ""                                   # same phone, someone else
    assert S.same(P, _row(last="Leigh")) == "sure"                     # last name corrected after the copy (12/21)
    assert S.same(P, dict(_row(last="Leigh", phone=""), mail="a@example.com")) == "sure"
    assert S.same(P, dict(_row(first="", last="", phone=""), cells=["1", "Ann Leigh", "(214) 555-0101"])) == "sure"
    assert S.same(P, dict(_row(first="", last=""), fname="Ann", lname="Lee")) == "sure"      # the old boxes carry the name as data


def test_two_rows_with_one_name_and_no_phone_are_nobody():
    assert S.find(P, [_row(phone=""), _row(phone="")]) is None
    assert S.find(P, [_row(phone=""), _row()])["cells"][3] == "(214) 555-0101"                # the sure one wins
    assert S.find(P, [_row(first="Bo")]) is None


def test_showed_reads_the_ticked_box_and_the_time_reads_the_slot():
    assert S.showed(_row()) == "" and S.showed(_row(ticked="yes")) == "yes" and S.showed(_row(ticked="no")) == "no"
    assert S.time_of(_row()) == "10:30 AM" and S.time_of(_row(time="")) == ""
    other = dict(_row(), radios=[_radio(0, "1", "Yes", True, show=False)])                   # some other radio in the row
    assert S.showed(other) == ""


def test_carloss_yes_and_no_are_both_copied_onto_an_unmarked_row():
    plan = lambda src, dst: S.plan_for(P, src, dst)["plan"]
    assert plan(_row(ticked="yes"), _row()) == "mark yes"
    assert plan(_row(ticked="yes"), _row(ticked="yes")) == "already yes"
    assert plan(_row(ticked="no"), _row()) == "mark no"                                       # Carlos 12/11: no-shows get No
    assert plan(_row(ticked="no"), _row(ticked="no")) == "already no"
    assert plan(_row(), _row()).startswith("leave: not marked")
    assert plan(None, _row()).startswith("leave: not found on Carlos")
    assert plan(_row(ticked="yes"), None).startswith("leave: not found on Nicolas")
    assert plan(_row(ticked="yes"), _row(ticked="no")) == "change to yes"                     # a late No that showed: follows Carlos
    assert plan(_row(ticked="no"), _row(ticked="yes")) == "change to no"
    assert plan(_row(), _row(ticked="no")).startswith("leave: not marked")                    # never un-ticked
    odd = dict(_row(), radios=[_radio(0, "7", "", True)])
    assert plan(_row(ticked="yes"), odd).startswith("leave: Nicolas's calendar reads")


def test_a_save_that_would_send_anything_is_caught():
    assert S.sends("calId=4&sendEmail=false&sendSms=false&emailType=53")  is False
    assert S.sends("value=2&sendSms=true&calId=4") and S.sends("x=1&sendEmail=1") and S.sends("send_text=yes")
    assert not S.sends("") and not S.sends("sendSmsTemplate=0")


def test_a_row_without_a_labelled_yes_box_is_left_alone():
    bare = dict(_row(), radios=[_radio(0, "1", ""), _radio(1, "2", "")])
    assert S.yes_radio(bare) is None and S.yes_radio(_row())["k"] == 0
    assert S.plan_for(P, _row(ticked="yes"), bare)["plan"].startswith("leave: the row offers no single Yes")
    assert S.no_radio(_row())["k"] == 1 and S.no_radio(bare) is None
    assert S.plan_for(P, _row(ticked="no"), bare)["plan"].startswith("leave: the row offers no single No")
    assert S.showed(dict(_row(), radios=[_radio(0, "1", "", True)])) == "yes"               # reading falls back on the value


def test_the_log_line_counts_and_the_shape_names_nobody():
    plans = [{"plan": "mark yes"}, {"plan": "mark yes"}, {"plan": "mark no"}, {"plan": "leave: not marked yet on Carlos's calendar"},
             {"plan": "already yes"}, {"plan": "change to yes"}]
    assert S.counts(plans) == "2 mark yes, 1 mark no, 1 change to yes, 1 already yes, 1 leave"
    rows = [dict(_row(first="Zed%d" % i, ticked="yes" if i < 2 else ""), links=["Zed%d Q" % i, "Reschedule"]) for i in range(4)]
    shape = S._shape(rows)
    assert "Zed" not in str(shape) and "4x Reschedule" in shape["links"] and "yes: 2" in shape["showed"]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
