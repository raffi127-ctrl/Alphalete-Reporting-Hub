import datetime as dt
import unittest

from automations.rc_contact_sync import watch as W

US = "9450000000"            # Taylor's line
PAT = "2145550101"           # a customer
PAT2 = "2145550102"          # the same customer's line 2
REP = "8175550199"           # a rep, in two customers' threads
SAM = "2145550103"           # another customer
NAMES = {PAT: "Pat Example", PAT2: "Pat Example - Line 2", SAM: "Sam Sample", REP: "Rae Seller"}


def msg(when, frm, to, body, out=False):
    return {"creationTime": "2026-12-20T%s:00Z" % when, "direction": "Outbound" if out else "Inbound",
            "from": {"phoneNumber": "+1" + frm}, "to": [{"phoneNumber": "+1" + n} for n in to],
            "subject": body}


def call(hhmm, frm, to, inbound=True, result="Missed"):
    return {"when": dt.datetime(2026, 12, 20, int(hhmm[:2]), int(hhmm[3:])), "inbound": inbound,
            "from": frm, "to": to, "result": result, "seconds": 0}


def run(msgs, calls=()):
    ours = {US}
    return W.waiting(msgs, list(calls), NAMES, ours, W.find_reps(msgs, ours))


class Waiting(unittest.TestCase):
    def test_unanswered_question_is_listed(self):
        got = run([msg("15:00", PAT, [US], "Where is my other phone?")])
        self.assertEqual([w["who"] for w in got], ["Pat Example"])
        self.assertEqual(got[0]["texts"][0][1], "Where is my other phone?")

    def test_typed_answer_clears_it_but_a_template_does_not(self):
        q = msg("15:00", PAT, [US], "Where is my other phone?")
        auto = msg("15:10", US, [PAT], "Hello! This is Taylor with AT&T. I see that your device(s) have been delivered!", out=True)
        typed = msg("15:20", US, [PAT], "It ships Monday", out=True)
        self.assertEqual(len(run([q, auto])), 1)
        self.assertEqual(run([q, auto, typed]), [])

    def test_a_question_after_our_answer_is_open_again(self):
        got = run([msg("15:00", PAT, [US], "Hi?"), msg("15:20", US, [PAT], "Hi Pat", out=True),
                   msg("16:00", PAT, [US], "Can you call me about my bill")])
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0]["texts"]), 1)

    def test_ok_thanks_and_tapbacks_need_no_reply(self):
        for body in ("Ok", "Thank you!", "gracias", "", 'Liked "see you then"'):
            self.assertEqual(run([msg("15:00", PAT, [US], body)]), [], body)

    def test_line_numbers_are_the_same_person(self):
        got = run([msg("15:00", PAT2, [US], "My second phone won't turn on"),
                   msg("15:30", US, [PAT], "Try holding the side button", out=True)])
        self.assertEqual(got, [])

    def test_missed_call_needs_a_reply_until_we_call_back(self):
        self.assertEqual(run([], [call("14:00", PAT, US)])[0]["calls"][0][1], "Missed")
        self.assertEqual(run([], [call("14:00", PAT, US), call("14:30", US, PAT, inbound=False)]), [])
        self.assertEqual(run([], [call("14:00", PAT, US, result="Accepted")]), [])

    def test_rep_answering_in_the_group_thread_counts(self):
        msgs = [msg("13:00", REP, [US, SAM], "Welcome Sam! Order # 99-1 BAN # 1"),
                msg("14:00", PAT, [US, REP], "When do I get my phone"),
                msg("14:30", REP, [US, PAT], "It ships tomorrow Pat")]
        self.assertEqual(run(msgs), [])

    def test_rep_wrapup_in_a_thread_is_not_a_request(self):
        msgs = [msg("13:00", REP, [US, SAM], "Hi Sam! Here's your order wrap-up. Order # 99-1 BAN # 1"),
                msg("13:05", REP, [US, PAT], "Hi Pat! Here's your order wrap-up. Order # 99-2 BAN # 2")]
        self.assertEqual(run(msgs), [])

    def test_rep_asking_taylor_is_listed(self):
        msgs = [msg("13:00", REP, [US, SAM], "Hi Sam"), msg("13:05", REP, [US, PAT], "Hi Pat"),
                msg("14:00", REP, [US, SAM], "Hey Taylor can you activate Sam's SIM?")]
        self.assertEqual([w["who"] for w in run(msgs)], ["Rae Seller"])

    def test_toll_free_robots_are_ignored(self):
        self.assertEqual(run([msg("15:00", "8554197365", [US], "Hi, it's AT&T. Thanks for requesting a callback!")]), [])

    def test_unknown_number_is_its_own_person(self):
        got = run([msg("15:00", "4695550000", [US], "Who do I talk to about my order?")])
        self.assertEqual(got[0]["who"], "+14695550000")

    def test_reps_pasted_wrapups_are_not_requests(self):
        for body in ("D2D Wrap Up Old Account # 1 Number Transfer Pin: 2 AT&T 4 Digit PIN # 123456",
                     "Hello, It's Robert ! Welcome to Verizon. Office Location Code: Q1",
                     "Hola Jesus, es Annett. Gracias por escoger AT&T! Here's your order wrap-up. Order # 99-1 BAN # 1"):
            self.assertEqual(run([msg("15:00", PAT, [US], body)]), [], body)

    def test_short_signoffs_close_it_but_a_question_does_not(self):
        for body in ("Yes thanks", "Okay, I will do that", "don't worry i already talk to that text about the watches"):
            self.assertEqual(run([msg("15:00", PAT, [US], body)]), [], body)
        for body in ("Ok but when does it ship?", "Yes I still need help activating my second line and the watch please"):
            self.assertEqual(len(run([msg("15:00", PAT, [US], body)])), 1, body)

    def test_a_closer_after_a_question_closes_it(self):
        self.assertEqual(run([msg("15:00", PAT, [US], "where do I track the phone"),
                              msg("15:10", PAT, [US], "Ok I see the tracking number")]), [])

    def test_a_photo_with_no_words_does_not_close_the_question_before_it(self):
        photo = dict(msg("15:01", PAT, [US], " "), attachments=[{"contentType": "text/plain"},
                                                                {"contentType": "image/png"}])
        got = run([msg("15:00", PAT, [US], "We got charged, I thought we didn't have to pay"), photo])
        self.assertEqual([t[1] for t in got[0]["texts"]],
                         ["We got charged, I thought we didn't have to pay", W.PHOTO_ONLY])
        self.assertEqual(len(run([photo])), 1)
        self.assertEqual(run([msg("15:00", PAT, [US], " ")]), [])       # blank, no picture

    def test_only_the_texts_that_need_a_reply_are_shown_newest_person_first(self):
        got = run([msg("12:00", SAM, [US], "Ok"), msg("13:00", SAM, [US], "When does it ship?"),
                   msg("15:00", PAT, [US], "My bill is wrong")])
        self.assertEqual([w["who"] for w in got], ["Pat Example", "Sam Sample"])
        self.assertEqual([b for _, b in got[1]["texts"]], ["When does it ship?"])
        self.assertTrue(got[1]["since"].endswith(got[1]["texts"][0][0][11:]))


class Posting(unittest.TestCase):
    def test_only_new_since_last_post(self):
        items = [{"who": "Pat Example", "newest": "2026-12-20 15:00"},
                 {"who": "Sam Sample", "newest": "2026-12-20 16:00"}]
        state = {"Pat Example": "2026-12-20 15:00", "Sam Sample": "2026-12-20 12:00"}
        self.assertEqual([w["who"] for w in W.new_since_post(items, state)], ["Sam Sample"])

    def test_slack_text(self):
        now = dt.datetime(2026, 12, 20, 16, 0)
        items = [{"who": "Pat Example", "numbers": [PAT], "since": "2026-12-19 13:05",
                  "newest": "2026-12-20 15:00", "texts": [("2026-12-20 15:00", "Where is my phone?")],
                  "calls": [("2026-12-19 13:05", "Voicemail")]}]
        t = W.slack_text(items, {PAT: "Rae Seller"}, now, still=2)
        self.assertIn("*Pat Example*  214-555-0101  ·  rep: Rae Seller  ·  waiting since yesterday 1:05pm", t)
        self.assertIn("missed call yesterday 1:05pm (Voicemail)", t)
        self.assertIn("> Where is my phone?  _(today 3:00pm)_", t)
        self.assertIn("2 more from earlier", t)

    def test_window(self):
        until = dt.date(2026, 12, 27)
        self.assertTrue(W.in_window(dt.datetime(2026, 12, 20, 7, 5), until))
        self.assertTrue(W.in_window(dt.datetime(2026, 12, 27, 22, 5), until))
        self.assertFalse(W.in_window(dt.datetime(2026, 12, 21, 3, 5), until))
        self.assertFalse(W.in_window(dt.datetime(2026, 12, 28, 9, 5), until))



class MatchesTest(unittest.TestCase):
    def test_any_phrase_case_ignored(self):
        msgs = [{"subject": "Your card shows Pending Valid Payment"}, {"subject": "hola"},
                {"subject": None}, {"subject": "first bill is prorated"}]
        got = W.matches(msgs, ["pending valid", "PRORATED", " "])
        self.assertEqual([m["subject"] for m in got],
                         ["Your card shows Pending Valid Payment", "first bill is prorated"])


class AskingTest(unittest.TestCase):
    """12/25: two customers were hidden as sign-offs while asking for something."""
    def test_asks_with_polite_words_stay_open(self):
        for t in ("Hey Taylor I'm available right now. Thank you",
                  "Yeah I will need help activating the new phone",
                  "Ok it's still not working", "Gracias, necesito ayuda",
                  "Yes please call me", "Estoy disponible, gracias"):
            self.assertFalse(W.is_closer(t), t)

    def test_real_sign_offs_stay_closed(self):
        for t in ("I got it figured out, thank you!", "Yes thanks", "Okay, I will do that",
                  "Thanks for your help", "Thank you for all the help", "Gracias por su ayuda",
                  "We don't need anything, thank you", "No need, thanks", "I don\u2019t need help thanks",
                  "Ya no necesito nada, gracias"):
            self.assertTrue(W.is_closer(t), t)


class Recordings(unittest.TestCase):
    def test_only_calls_with_audio_count_as_recorded(self):
        got = W.recording_summary([
            {"startTime": "a", "result": "Accepted", "duration": 60,
             "recording": {"type": "Automatic", "contentUri": "https://example.test/1"}},
            {"startTime": "b", "result": "Call connected", "duration": 5},
            {"startTime": "c", "result": "Missed"}])
        self.assertEqual((got["calls"], got["answered"]), (3, 2))
        self.assertEqual(got["recorded"], [("a", "Automatic", 60, "https://example.test/1")])

    def test_audio_file_is_named_for_the_other_side(self):
        call = {"startTime": "2026-01-02T18:00:00Z", "from": {"phoneNumber": "+15550001111"},
                "to": {"phoneNumber": "+15550002222"}}
        self.assertTrue(W.call_file_name(dict(call, direction="Inbound")).endswith("_IN_5550001111.mp3"))
        self.assertTrue(W.call_file_name(dict(call, direction="Outbound")).endswith("_OUT_5550002222.mp3"))

    def test_audio_parts_from_separate_runs_join_back(self):
        import io
        import zipfile
        files = [("a.mp3", b"x" * 700), ("b.mp3", b"y" * 900)]
        parts = W.zip_part(files, 1, 500)[1]
        whole = b"".join(W.zip_part(files, i + 1, 500)[0] for i in range(parts))
        z = zipfile.ZipFile(io.BytesIO(whole))
        self.assertIsNone(z.testzip())
        self.assertEqual([(n, z.read(n)) for n in z.namelist()], files)
        self.assertEqual(W.zip_part(files, parts + 1, 500)[0], b"")

    def test_no_calls(self):
        self.assertEqual(W.recording_summary([]), {"calls": 0, "answered": 0, "recorded": []})


if __name__ == "__main__":
    unittest.main()
