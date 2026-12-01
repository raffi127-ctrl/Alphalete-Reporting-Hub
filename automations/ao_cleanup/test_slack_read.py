"""_paged: a page cut off in transit is asked for again; a real error is not.

    python -m unittest automations.ao_cleanup.test_slack_read
"""
import http.client
import unittest

from automations.ao_cleanup import slack_read


class PagedRetry(unittest.TestCase):
    def test_incomplete_read_is_retried(self):
        calls = []

        def fn(cursor=None, limit=200):
            calls.append(cursor)
            if len(calls) == 1:
                raise http.client.IncompleteRead(b"x" * 10, 100)
            return {"members": [{"id": "U1"}], "response_metadata": {}}

        out = slack_read._paged(fn, "members", sleep=lambda s: None)
        self.assertEqual(out, [{"id": "U1"}])
        self.assertEqual(len(calls), 2)

    def test_real_error_is_not_retried(self):
        calls = []

        def fn(cursor=None, limit=200):
            calls.append(cursor)
            raise ValueError("invalid_auth")

        with self.assertRaises(ValueError):
            slack_read._paged(fn, "members", sleep=lambda s: None)
        self.assertEqual(len(calls), 1)

    def test_gives_up_after_five_drops(self):
        def fn(cursor=None, limit=200):
            raise http.client.IncompleteRead(b"", 100)

        with self.assertRaises(http.client.IncompleteRead):
            slack_read._paged(fn, "members", sleep=lambda s: None)


if __name__ == "__main__":
    unittest.main()
