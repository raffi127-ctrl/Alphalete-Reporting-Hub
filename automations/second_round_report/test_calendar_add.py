"""calendar_add: the checks that decide whether a person may be entered (no browser)."""
import datetime as dt

from automations.second_round_report import calendar_add as A

TODAY = dt.date(2026, 12, 6)


def _p(**kw):
    p = {"key": "r1", "first": "Ann", "last": "Lee", "phone": "2145550101", "email": "a@example.com", "job_board": "Indeed",
         "start_date": "2026-12-07", "start_time": "8:00 AM", "status": "", "rownum": 2}
    p.update(kw)
    return p


def test_tab_rows_become_people_with_their_row_number():
    rows = [["r3213", "Ann", "Lee", "(214) 555-0101", "a@example.com", "Indeed", "2026-12-07", "8:00 AM"],
            [],
            ["r3218", "Bo", "Kim", "1 214 555 0102", "", "Indeed", "2026-12-07", "8:00 AM", "done", "bob"]]
    ps = A.clean_people(rows)
    assert [(p["rownum"], p["key"], p["phone"], p["status"]) for p in ps] == [(2, "r3213", "2145550101", ""), (4, "r3218", "2145550102", "done")]


def test_a_row_the_form_cannot_take_is_named_not_guessed():
    assert A.problem(_p(), TODAY) is None
    assert "name" in A.problem(_p(last=""), TODAY)
    assert "ten digits" in A.problem(_p(phone="555010"), TODAY)
    assert "before today" in A.problem(_p(start_date="2026-12-04"), TODAY)          # the site takes today or later
    assert "YYYY-MM-DD" in A.problem(_p(start_date="12/7/2026"), TODAY)
    assert "three weeks" in A.problem(_p(start_date="2027-02-01"), TODAY)
    assert "8:00 AM" in A.problem(_p(start_time="8am"), TODAY)
    assert "job board" in A.problem(_p(job_board=""), TODAY)
    assert A.problem(_p(start_date="2026-12-06"), TODAY) is None                     # today itself is allowed


def test_a_row_with_no_start_date_is_a_second_round_only():
    assert A.problem(_p(start_date="", start_time=""), TODAY) is None
    assert "YYYY-MM-DD" in A.problem(_p(start_date="", start_time="8:00 AM"), TODAY)   # half a start is a mistake
    assert "job board" in A.problem(_p(start_date="", start_time="", job_board=""), TODAY)


def test_the_tab_carries_done_by_and_the_calendar_day():
    row = ["N 12/07 #1", "Ann", "Lee", "2145550101", "a@example.com", "Indeed", "", "", "2nd only", "show2", "", "",
           "Nicolas Murrugarra", "", "2026-12-07"]
    p = A.clean_people([row, row[:8]])
    assert (p[0]["leader"], p[0]["leader_status"], p[0]["calendar_day"], p[0]["status"]) == ("Nicolas Murrugarra", "", "2026-12-07", "2nd only")
    assert (p[1]["leader"], p[1]["calendar_day"]) == ("", "")              # the first batch's rows have neither


SMS_EMPTY = "".join("Type %d:\nSMS for it\nNone Created\tCreate New\nSENDS BY DEFAULT\nNothing is sent for this type: no template is activated.\n" % i
                    for i in range(37))
EMAIL_EMPTY = "".join("Type %d\nEmail for it\nFound : 0\nMultiples?: Yes\nCreate New\n" % i for i in range(36))


def test_nobody_is_entered_unless_every_template_type_is_empty():
    ok, why = A.templates_empty(SMS_EMPTY, EMAIL_EMPTY)
    assert ok and "37 sms" in why and "36 email" in why
    one_sms = SMS_EMPTY.replace("None Created\tCreate New\nSENDS BY DEFAULT\nNothing is sent for this type: no template is activated.",
                                "Welcome text\tEdit\nSENDS BY DEFAULT", 1)
    assert A.templates_empty(one_sms, EMAIL_EMPTY)[0] is False
    assert A.templates_empty(SMS_EMPTY, EMAIL_EMPTY.replace("Found : 0", "Found : 2", 1))[0] is False
    # a page that did not load (login wall, error) is not "empty"
    assert A.templates_empty("", "")[0] is False
    assert A.templates_empty("Sign in", EMAIL_EMPTY)[0] is False


def test_the_next_step_is_read_off_the_calendar():
    none = {"n": 0}
    assert A.next_step({"first": none, "second": none}) == "enter"
    assert A.next_step({"first": {"n": 1, "showed": False}, "second": none}) == "show1"
    assert A.next_step({"first": {"n": 1, "showed": True}, "second": none}) == "sched2"
    first = {"n": 1, "showed": True, "action": "Assigned 2nd (Dec 06, 10:30 AM) | Pause"}
    assert A.next_step({"first": first, "second": {"n": 1, "showed": False, "links": "Reschedule 2nd | Pause"}}) == "show2"
    assert A.next_step({"first": first, "second": {"n": 1, "showed": True, "links": "Ann | Bring on Board | Disqualify",
                                                    "action": "Bring on Board | Disqualify | Decline | Pause"}}) == "bob"
    assert A.next_step({"first": first, "second": {"n": 1, "showed": True, "links": "Ann",
                                                    "action": "Brought on Board (Dec 07) | Pause"}}) == "done"
    # the five-section calendar (12/11): the hire link reads "First Day of Sales", a hire reads "In Training ("
    assert A.next_step({"first": first, "second": {"n": 1, "showed": True, "links": "Ann | First Day of Sales | | Disqualify",
                                                    "action": "First Day of Sales | Disqualify | Decline | Pause"}}) == "bob"
    assert A.next_step({"first": first, "second": {"n": 1, "showed": True, "links": "Ann",
                                                    "action": "In Training (Dec 14, 10:00 AM) | Pause"}}) == "done"


def test_a_save_that_would_send_is_caught():
    assert not A.sends("method=update_offerPosition&calId=2&iviewId=1&offerTypeId=1")
    assert not A.sends("calId=4&sendEmail=false&sendSms=false&emailType=53")
    assert A.sends("sendSms=true") and A.sends("a=1&sendEmail=1&b=2")


def test_done_by_is_the_one_matching_name_never_a_guess():
    opts = [{"v": "0", "t": "None"}, {"v": "811", "t": "Nicolas  Murrugarra"}, {"v": "812", "t": "William Baltista"}]
    assert A.pick_leader(opts, "nicolas murrugarra") == "811"
    assert A.pick_leader(opts, "William Bautista") is None            # the list spells him Baltista: no near-miss pick
    assert A.pick_leader(opts, "None") is None                        # "None" is never a leader
    assert A.pick_leader(opts + [{"v": "900", "t": "Nicolas Murrugarra"}], "Nicolas Murrugarra") is None   # two of them
    assert A.pick_leader([], "Nicolas Murrugarra") is None


def test_slots_are_the_forms_half_hours():
    assert A.SLOTS[0] == "7:00 AM" and A.SLOTS[1] == "7:30 AM" and A.SLOTS[10] == "12:00 PM" and A.SLOTS[-1] == "7:30 PM"
    assert len(A.SLOTS) == 26 and len(set(A.SLOTS)) == 26


def test_it_only_ever_acts_in_nicos_office():
    from automations.second_round_report import calendar_walk as W
    assert A.OFFICE == "23536" and A.OFFICE in W.ALLOWED_OFFICES


if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)


def test_a_slot_reads_as_minutes_after_midnight():
    assert A.slot_minutes("7:00 AM") == 420
    assert A.slot_minutes("12:00 PM") == 720
    assert A.slot_minutes("12:30 AM") == 30
    assert A.slot_minutes("2:30 PM") == 870


def test_the_second_interview_takes_a_time_still_ahead_of_the_clock():
    offered = A.SLOTS
    # 1 PM: the row's own 3:00 PM is ahead, so it stays
    assert A.pick_slot(offered, "3:00 PM", 13 * 60, 17) == "3:00 PM"
    # 1 PM: the row's own 9:00 AM is past, so a slot after 1:15 PM is taken
    got = A.pick_slot(offered, "9:00 AM", 13 * 60, 17)
    assert A.slot_minutes(got) >= 13 * 60 + 15
    # rows are spread over the slots ahead, not piled on one
    assert len({A.pick_slot(offered, "9:00 AM", 13 * 60, n) for n in range(2, 12)}) > 5
    # 8 PM: nothing is ahead, the row's own slot is kept
    assert A.pick_slot(offered, "4:30 PM", 20 * 60, 45) == "4:30 PM"


def test_schedule_2nd_goes_out_with_its_text_flag_off_and_nothing_else_does():
    post = ("method=schedule2ndAJAX&rqst=T&ivId=1&interviewDate=12%2F14%2F2026&iTime=3%3A30+PM&accId=12804"
            "&emailId=0&smsId=0&sendSMS=1&dtEasyDate=mm%2Fdd%2Fyyyy&userId=1&emailType=6&notes=")
    q = A.quiet(post)
    assert q is not None and "sendSMS=0" in q and not A.sends(q)
    assert q.replace("sendSMS=0", "sendSMS=1") == post
    # a text or an email picked: still blocked
    assert A.quiet(post.replace("smsId=0", "smsId=55")) is None
    assert A.quiet(post.replace("emailId=0", "emailId=9")) is None
    # any other save with a send flag: still blocked
    assert A.quiet("method=saveShowUpAJAX&value=1&sendEmail=true&sendSms=false") is None


def test_the_day_a_schedule_2nd_books_is_read_off_the_save():
    post = "method=schedule2ndAJAX&rqst=T&ivId=1&interviewDate=12%2F14%2F2026&iTime=3%3A30+PM&emailId=0&smsId=0&sendSMS=1"
    assert A.sched2_day(post) == "12-14-2026"
    assert A.sched2_day(post.replace("12%2F14", "12%2F12")) == "12-12-2026"
    assert A.sched2_day("method=saveShowUpAJAX&value=1") is None


def test_the_start_date_is_stepped_from_the_day_the_box_opened_on():
    xmas, start = dt.date(2026, 12, 25), dt.date(2026, 12, 28)
    assert A.picker_day("12/18/2026") == dt.date(2026, 12, 18) and A.picker_day("12-18-2026") == dt.date(2026, 12, 18)
    assert A.picker_day("") is None and A.picker_day("Friday") is None
    assert A.bob_steps(start, dt.date(2026, 12, 18), xmas) == 10     # opened off last Friday's calendar (12/25)
    assert A.bob_steps(start, xmas, xmas) == 3                       # opened off today's
    assert A.bob_steps(start, None, xmas) == 3                       # no date read: count from today, as before
    for shown, s in ((dt.date(2026, 12, 29), start), (xmas, dt.date(2026, 12, 24))):
        try:
            A.bob_steps(s, shown, xmas)
        except A.AddStop:
            continue
        raise AssertionError("stepped backwards or into the past")
