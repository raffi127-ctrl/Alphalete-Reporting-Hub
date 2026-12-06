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


if __name__ == "__main__":
    unittest.main()
