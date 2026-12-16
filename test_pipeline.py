import unittest

from pipeline import summarize


class ReportingTest(unittest.TestCase):
    def test_absence_invalid_and_threshold(self):
        rows = []
        for station, valid in (("zero", 0), ("low", 17), ("ok", 18)):
            rows.extend(
                {"station": station, "date": "2024-01-01", "slot": hour,
                 "value": "12" if hour <= valid else "999",
                 "flag": "V" if hour <= valid else "N"}
                for hour in range(1, 25)
            )
        report = {(row["station"], row["date"]): row for row in summarize(rows)}
        self.assertEqual(report["zero", "2024-01-01"]["status"], "insufficient")
        self.assertEqual(report["low", "2024-01-01"]["status"], "insufficient")
        self.assertEqual(report["ok", "2024-01-01"]["mean"], "12.000000")
        self.assertEqual(report["ok", "2024-01-02"]["status"], "absent")

    def test_colliding_station_hours_fail(self):
        row = {"station": "1", "date": "2024-01-01", "slot": 1, "value": "1", "flag": "V"}
        with self.assertRaises(ValueError):
            list(summarize([row, row]))
