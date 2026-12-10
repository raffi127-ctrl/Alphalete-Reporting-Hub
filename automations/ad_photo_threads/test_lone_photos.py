"""Photo-only replies go with the names next to them (Jacob 12/10)."""
import unittest

from automations.ad_photo_threads import collect

IMG = {"files": [{"mimetype": "image/png", "id": "F1"}]}


def names(user="U1", text="9:00 :white_check_mark: Ann Lee // retail"):
    return {"user": user, "text": text}


def photo(user="U1", text=""):
    return {"user": user, "text": text, **IMG}


class PairLonePhotos(unittest.TestCase):
    def test_names_then_photo(self):          # Jacob 12/9
        msgs = [names(), photo(), names(), photo(), names(text="no show")]
        at = [["a"], [], ["b"], [], []]
        self.assertEqual(collect.pair_lone_photos(msgs, at), {1: 0, 3: 2})

    def test_photo_then_names(self):          # Jacob 12/8
        msgs = [photo(), names(), photo(), names()]
        at = [[], ["a"], [], ["b"]]
        self.assertEqual(collect.pair_lone_photos(msgs, at), {0: 1, 2: 3})

    def test_two_photos_in_a_row_both_go(self):
        msgs = [names(), photo(), photo()]
        self.assertEqual(collect.pair_lone_photos(msgs, [["a"], [], []]), {1: 0, 2: 0})

    def test_names_reply_with_its_own_photo_takes_none(self):
        msgs = [{**names(), **IMG}, photo()]
        self.assertEqual(collect.pair_lone_photos(msgs, [["a"], []]), {})

    def test_other_person_never(self):
        msgs = [names(user="U1"), photo(user="U2")]
        self.assertEqual(collect.pair_lone_photos(msgs, [["a"], []]), {})

    def test_photo_with_words_is_not_lone(self):
        msgs = [names(), photo(text="Pierre Macon // already scheduled")]
        self.assertEqual(collect.pair_lone_photos(msgs, [["a"], []]), {})

    def test_no_lone_photo_untouched(self):
        self.assertEqual(collect.pair_lone_photos([names()], [["a"]]), {})


if __name__ == "__main__":
    unittest.main()
