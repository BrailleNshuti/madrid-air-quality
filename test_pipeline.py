import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pipeline
from pipeline import summarize, verify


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
        with self.assertRaises(ValueError):
            list(summarize([dict(row, slot=25)]))

    def test_readback_guard_rejects_stray_missing_and_changed_fields(self):
        row = {"_id": "fixture:2024-01-01:01", "point": "fixture", "station": "1",
               "metric": 8, "date": "2024-01-01", "slot": 1, "value": "12", "flag": "V",
               "unit": "ug/m3", "payload": {}}
        expected = {row["_id"]: pipeline.signature(row)}
        def database(rows):
            return SimpleNamespace(slots=SimpleNamespace(find=lambda: iter(rows)))
        self.assertEqual(len(verify(database([row]), expected, True)), 1)
        for rows in ([row, dict(row, _id="stray")], [], [dict(row, value="99")],
                     [dict(row, unknown="extra")], [dict(row, slot=True)], [row, row]):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                verify(database(rows), expected)

    def test_archive_rejected_before_database_access(self):
        class NoDatabaseAccess:
            def __getattr__(self, _):
                raise AssertionError("archive must be checked before accessing database")
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "missing.zip"
            bad = Path(folder) / "bad.zip"
            bad.write_bytes(b"not the pinned archive")
            for path, error in ((missing, OSError), (bad, ValueError)):
                with patch.object(pipeline, "ARCHIVE", path), self.assertRaises(error):
                    pipeline.load(NoDatabaseAccess(), None, None)


if __name__ == "__main__":
    unittest.main()
