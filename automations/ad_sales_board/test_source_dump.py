"""python -m automations.ad_sales_board.test_source_dump"""
from automations.ad_sales_board.source_dump import parse_window, table_rows

HTML = """<table><tr><th>Email Inbox</th><th>Email Subject Line</th><th>Process Emails</th>
<th>Second Interviews Booked</th></tr>
<tr><td>a@hawk.com</td><td>AT&amp;T Sales Representative, Dallas, TX</td><td>12</td><td>3</td></tr>
<tr><td>b@revolt.com</td><td>AT&amp;T Sales Representative, Dallas, TX</td><td>9</td><td>2</td></tr>
<tr><td></td><td>Total</td><td>21</td><td>5</td></tr></table>"""


def test():
    assert parse_window("wk=12-07-2026..12-13-2026") == ("wk", "12-07-2026", "12-13-2026")
    try:
        parse_window("wk=12-07-2026..13-40-2026")
        raise AssertionError("bad date accepted")
    except ValueError:
        pass
    try:
        import lxml  # noqa: F401 -- pandas.read_html needs it (Lucy 2 has it)
    except ImportError:
        print("ok (table check skipped: no lxml here)")
        return
    others, rows = table_rows(HTML)
    assert others == ["Process Emails", "Second Interviews Booked"], others
    assert len(rows) == 2, rows                     # the total row has no inbox
    assert rows[0][:2] == ["a@hawk.com", "AT&T Sales Representative, Dallas, TX"]
    assert rows[1][2:] == ["9", "2"], rows[1]
    _, allrows = table_rows(HTML, keep_blank=True)
    assert len(allrows) == 3 and allrows[2][:2] == ["(none)", "Total"], allrows
    print("ok")


if __name__ == "__main__":
    test()
