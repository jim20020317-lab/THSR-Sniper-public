import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import agent


class AgentTest(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["agent.py", *args]), redirect_stdout(out), redirect_stderr(err):
            status = agent.main()
        return status, json.loads(err.getvalue() if status == 2 else out.getvalue())

    def test_catalog(self):
        self.assertEqual(self.run_cli("stations")[1][-1], {"id": 12, "name": "Zuoying"})
        self.assertEqual(self.run_cli("times")[1][6], {"id": 7, "time": "08:00"})

    def test_same_station(self):
        status, result = self.run_cli("timetable", "--from", "2", "--to", "2", "--date", "2027-01-10")
        self.assertEqual(status, 2)
        self.assertIn("error", result)

    @patch("thsr_py.timetable.fetch_daily_timetable")
    def test_window_and_unavailable(self, fetch):
        args = ["timetable", "--from", "2", "--to", "7", "--date", "2027-01-10", "--time", "7"]
        trains = [{"train_no": str(i), "departure_time": t}
                  for i, t in enumerate(["07:59", "08:00", "08:30", "08:31"], 1)]
        fetch.return_value = dict(from_station=2, to_station=7, date="2027/01/10",
                                  timetable_available=True, error=None, trains=trains, total_trains=4)
        status, result = self.run_cli(*args)
        self.assertEqual(status, 0)
        self.assertEqual(result["matched_trains"], trains[1:3])
        fetch.return_value.update(timetable_available=False, trains=[], total_trains=0)
        self.assertEqual(self.run_cli(*args)[0], 1)
