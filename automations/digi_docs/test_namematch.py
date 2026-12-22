"""Which spellings are one person, and which refusals must survive.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.digi_docs.test_namematch

The cost of a wrong match here is a real person receiving somebody else's
contract, so the interesting tests are the ones that REFUSE.
"""
from __future__ import annotations

import unittest

from automations.digi_docs import namematch as nm

DIRECTORY = [
    "Lederius Arnold", "Abel Quinones", "Courtney Green", "Julian Rodriguez",
    "Juliet Rodriguez", "Carlos Reyes", "William Garvin", "Ana Olalde",
]


class SpellingNoiseIsNotADifferentPerson(unittest.TestCase):

    def test_an_apostrophe(self):
        self.assertEqual(("Lederius Arnold", "strict"),
                         nm.resolve("Le'derius Arnold", DIRECTORY))

    def test_an_accent(self):
        """ñ -> n. The strict rule never matched Quiñones to Quinones."""
        self.assertEqual(("Abel Quinones", "strict"),
                         nm.resolve("Abel Quiñones", DIRECTORY))

    def test_a_near_miss_first_name_with_a_unique_surname(self):
        self.assertEqual(("Courtney Green", "near-miss"),
                         nm.resolve("Cortney Green", DIRECTORY))

    def test_an_exact_match_is_still_strict(self):
        self.assertEqual(("Ana Olalde", "strict"),
                         nm.resolve("Ana Olalde", DIRECTORY))


class RefusalsThatMustSurvive(unittest.TestCase):

    def test_two_people_share_the_surname(self):
        """Julian and Juliet Rodriguez, 2026-09-14. Two surname-mates refuse
        however the first names look — this is the case the strict rule was
        built for and widening must not reach it."""
        self.assertEqual((None, ""), nm.resolve("Juliet Rodriguez", DIRECTORY))

    def test_a_shared_surname_and_a_different_person(self):
        """Angelina Reyes is not Carlos Reyes. A unique surname is necessary,
        not sufficient — the first names still have to resemble each other."""
        self.assertEqual((None, ""), nm.resolve("Angelina Reyes", DIRECTORY))

    def test_a_nickname_is_not_a_resemblance(self):
        """Billy IS William, and no letter-ratio can know that. There is no
        cutoff that matches Billy/William without also matching people who are
        not each other, so this refuses and the fact goes in the ICD Aliases
        sheet instead."""
        self.assertEqual((None, ""), nm.resolve("Billy Garvin", DIRECTORY))

    def test_a_name_nobody_in_the_directory_has(self):
        self.assertEqual((None, ""), nm.resolve("Quadarius Tarrio", DIRECTORY))

    def test_an_empty_directory(self):
        self.assertEqual((None, ""), nm.resolve("Ana Olalde", []))

    def test_a_blank_name(self):
        self.assertEqual((None, ""), nm.resolve("", DIRECTORY))


class TheRatioIsWhereItIs(unittest.TestCase):
    """Pinning the cutoff, since both neighbours matter."""

    def test_cortney_courtney_is_above_it(self):
        self.assertGreaterEqual(
            nm.difflib.SequenceMatcher(None, "cortney", "courtney").ratio(),
            nm.FIRST_NAME_RATIO)

    def test_billy_william_is_below_it(self):
        self.assertLess(
            nm.difflib.SequenceMatcher(None, "billy", "william").ratio(),
            nm.FIRST_NAME_RATIO)


class AGenerationalSuffixIsNotASurname(unittest.TestCase):
    """"Donnell Allen Jr" used to give the surname as "jr", so every surname
    rule looked for a rep called Jr. Found on Raf's board 2026-12-06: his
    Charter boxes were all ticked in OwnerVille and the board never learned
    it, because nothing could pair him to "Donnell Allen"."""

    def test_the_suffix_is_dropped_from_the_surname(self):
        self.assertEqual(nm.parts("Donnell Allen Jr"), ("donnell", "allen"))
        self.assertEqual(nm.parts("Donnell Allen Sr"), ("donnell", "allen"))
        self.assertEqual(nm.parts("Donnell Allen III"), ("donnell", "allen"))
        self.assertEqual(nm.parts("Donnell Allen, Jr."), ("donnell", "allen"))

    def test_it_pairs_both_ways_round(self):
        self.assertEqual(nm.resolve("Donnell Allen Jr", ["Donnell Allen"]),
                         ("Donnell Allen", "strict"))
        self.assertEqual(nm.resolve("Donnell Allen", ["Donnell Allen Jr"]),
                         ("Donnell Allen Jr", "strict"))

    def test_a_father_and_son_both_present_still_refuse(self):
        # The guard that makes this safe in a module whose failure is mailing
        # somebody else's contract: they now share a surname, so it refuses.
        self.assertEqual(
            nm.resolve("Donnell Allen Jr",
                       ["Donnell Allen", "Donnell Allen Jr"])[0],
            None)

    def test_a_two_word_name_is_not_reinterpreted(self):
        # "Allen Jr" could be a surname Jr with no first name given; collapsing
        # it to one name would be a guess, so it is left alone.
        self.assertEqual(nm.parts("Allen Jr"), ("allen", "jr"))

    def test_a_real_name_that_looks_like_a_suffix_is_not_eaten(self):
        # Only a TRAILING suffix goes, and only past two words.
        self.assertEqual(nm.parts("Vinh V Nguyen"), ("vinh", "nguyen"))
        self.assertEqual(nm.parts("Ivy Carter"), ("ivy", "carter"))


class AShortSurnameIsAWholeWord(unittest.TestCase):
    """Raf's 12.21 tab, 2026-12-22: a last name cut down to "n" matched the
    first OwnerVille name with an "n" in it, and that person's finished steps
    were ticked onto somebody who had never shown up."""

    def test_a_one_letter_last_name_matches_nobody(self):
        self.assertEqual((None, ""), nm.resolve("Sam n", ["Samson Hanley"]))
        self.assertEqual((None, ""), nm.resolve("Sam n", ["Samuel N Hanley"]))

    def test_an_initial_is_not_a_near_miss_either(self):
        self.assertEqual((None, ""), nm.resolve("Sam N", ["Samm N"]))

    def test_a_short_surname_inside_a_longer_one(self):
        self.assertEqual((None, ""), nm.resolve("Bill Ray", ["Billy Murray"]))
        self.assertEqual((None, ""), nm.resolve("Dana Lee", ["Dana Leeson"]))

    def test_a_short_surname_that_is_theirs_still_matches(self):
        self.assertEqual(("Billy Ray", "strict"),
                         nm.resolve("Bill Ray", ["Billy Ray", "Billy Murray"]))
        self.assertEqual(("Kim Li-Chen", "strict"),
                         nm.resolve("Kim Li", ["Kim Li-Chen"]))

    def test_a_longer_surname_still_matches_run_together(self):
        self.assertEqual(("Rosa Delacruz", "strict"),
                         nm.resolve("Rosa De La Cruz", ["Rosa Delacruz"]))


if __name__ == "__main__":
    unittest.main()
