import unittest

from automations.shared import vantura_stations as V

HDR = ["Territory Status", "Notes", "Territory Leader", "Rep #1", "Rep #2", "Rep #3"]


def tab(rides=3, blank=1, stations=True):
    """The tab's column A:F, the way the API hands it back (ragged rows)."""
    rows = [[" ", "", "`"], [], ["ALPHALETE NDS  (AT&T)"], ["CAR RIDES"], HDR]
    rows += [["Good", "Move somewhere", f"Leader{i} One", f"Rep{i} Two"] for i in range(rides)]
    rows += [[] for _ in range(blank)]
    if stations:
        rows += [["Stations"], ["Day 1", "", "Closing"], ["Stan Stationed", "", "Sue Stationed"]]
    rows += [["VERIZON (D2D)"], ["CAR RIDES"], ["Territory Status", "Notes", "Territory Leader", "Rep #2"],
             ["GOOD", "", "Vera Verizon", "Vic Verizon"], ["Stations"], ["Pitch"], ["Val Verizon"]]
    return rows


class RideBox(unittest.TestCase):
    def test_ends_at_the_stations_title_however_many_rows(self):
        for rides, blank in ((9, 1), (10, 0), (9, 8), (17, 0)):
            g = V.ride_grid(tab(rides, blank))
            self.assertEqual(len(g), rides + blank)
            self.assertEqual([r[0] for r in g if r[0]], [f"Leader{i} One" for i in range(rides)])

    def test_only_leaders_and_reps(self):
        names = {c for r in V.ride_grid(tab(2)) for c in r if c}
        self.assertEqual(names, {"Leader0 One", "Rep0 Two", "Leader1 One", "Rep1 Two"})

    def test_header_comes_first(self):
        self.assertEqual(V.ride_box(tab(1))[0], HDR)

    def test_no_stations_title_reads_nothing(self):
        self.assertEqual(V.ride_box(tab(3, stations=False)), [])
        self.assertEqual(V.ride_grid(tab(3, stations=False)), [])

    def test_no_header_or_empty_reads_nothing(self):
        for v in ([], None, [["CAR RIDES"], ["Stations"]]):
            self.assertEqual(V.ride_grid(v), [])


if __name__ == "__main__":
    unittest.main()
