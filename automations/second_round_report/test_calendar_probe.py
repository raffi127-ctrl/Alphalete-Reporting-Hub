"""calendar_probe: what it may open, what it masks, which office it picks."""
from automations.second_round_report import calendar_probe as C


def test_only_pure_menu_links_are_opened():
    assert C.safe_menu_link("index.cfm?rqst=AB12-CD34&p=102")
    assert C.safe_menu_link("https://applicantstream.com/index.cfm?p=501&rqst=AB12-CD34")
    # anything more on the link can be an action on this site
    assert not C.safe_menu_link("index.cfm?rqst=AB12&p=102&action=delete&id=7")
    assert not C.safe_menu_link("index.cfm?p=715&rqst=AB12&id=Total_Second_Interviews&dt=46000")
    assert not C.safe_menu_link("javascript:sendSMS(12)")
    assert not C.safe_menu_link("https://example.com/index.cfm?p=102&rqst=AB12")
    assert not C.safe_menu_link("index.cfm?rqst=AB12")
    assert not C.safe_menu_link("")


def test_token_email_and_phone_never_reach_the_sheet():
    s = C.mask("index.cfm?rqst=0A1B2C3D-4E5F-6789&p=102 ann.lee@example.com (214) 555-0101 and 2145550101")
    assert "0A1B2C3D" not in s and "rqst=T" in s
    assert "example.com" not in s and "<email>" in s
    assert "555" not in s and s.count("<phone>") == 2
    # the calendar writes them as 1 + ten digits (2026-12-19: those reached the tab)
    s = C.mask("Ann\tLee\t12145550101\t1 (214) 555-0101\t+1 214-555-0101")
    assert "555" not in s and s.count("<phone>") == 3


def test_the_bare_token_in_a_hidden_field_is_masked_too():
    # 2026-12-06: <input id=appstream_rqst value=TOKEN> carried it into the tab
    s = C.mask("0491ABCD-9F92-F42C-C529631F8BAF522F | ", phones=True)
    assert "0491ABCD" not in s and s.startswith("T")
    k = C.Sink(log=lambda *_: None)
    k.add("x", "CTRL", "input hidden id=appstream_rqst", "0491ABCD-9F92-F42C-C529631F8BAF522F | ", phones="b")
    assert "0491ABCD" not in "".join(k.rows[0])
    # a value cut to 30 characters is still most of the token (the walk's first dump did this)
    assert "050283DF" not in C.mask("input[hidden]#appstream_rqst value=050283DF-EE72-A3D5-CA2EAE77A7D (hidden)")


def test_an_email_in_a_posted_form_is_masked():
    s = C.mask("fname=Test&email=ann.lee%40example.com&notes=", phones=False)
    assert "example.com" not in s and "email=<email>&notes=" in s


def test_a_phone_posted_as_a_parameter_is_masked_even_in_a_url():
    s = C.mask("bob.cfc?method=saveEditBoB&bobId=2422515&phone=2145550102&cellPhone=&_phone=12145550102&role=Leader", phones=False)
    assert "5550102" not in s and "bobId=2422515" in s and "phone=<phone>" in s


def test_an_id_in_a_link_is_not_masked_as_a_phone():
    s = C.mask("index.cfm?p=715&rqst=0A1B2C3D-4E5F&accId=1234567890", phones=False)
    assert "accId=1234567890" in s and "0A1B2C3D" not in s
    k = C.Sink(log=lambda *_: None)
    k.add("x", "LINK", "call 214-555-0101", "index.cfm?id=1234567890", phones="a")
    assert k.rows[0][3] == "call <phone>" and k.rows[0][4] == "index.cfm?id=1234567890"


def test_the_office_opened_is_the_one_match_never_a_guess():
    two = ["23001 / Nicholas Smith / ACME INC", "24990 / Nicholas Murugara / VERTEX LLC"]
    assert C.pick_office(two, r"mur+[ua]g") == "24990"
    assert C.pick_office(two, r"zzz") is None                      # two candidates, none preferred
    assert C.pick_office(["24990 / Nicholas Murugara / VERTEX LLC"], r"zzz") == "24990"   # the only one listed
    assert C.pick_office(["(nothing listed)"], r"mur") is None
    assert C.pick_office([], r"mur") is None


def test_page_number():
    assert C.page_no("index.cfm?rqst=T&p=102") == "102"
    assert C.page_no("index.cfm?rqst=T") == ""


if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
