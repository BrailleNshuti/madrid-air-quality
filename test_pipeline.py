import csv
import hashlib
import io
import tempfile
from zipfile import ZipFile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pymongo.errors import AutoReconnect, CursorNotFound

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

    def test_verified_reporting_boundary_excludes_other_metrics(self):
        rows = [
            {"_id": f"no2:2024-01-01:{hour:02}", "point": "no2", "station": "1",
             "metric": 8, "date": "2024-01-01", "slot": hour, "value": "1.25",
             "flag": "V", "unit": "ug/m3", "payload": {}}
            for hour in range(1, 19)
        ]
        # Another pollutant at the same station/date/hour must not reach the
        # NO2-only summarizer, even though its raw record is source-verified.
        rows.append(dict(rows[0], _id="other:2024-01-01:01", point="other",
                         metric=7, value="999", unit=None))
        expected = {row["_id"]: pipeline.signature(row) for row in rows}
        db = SimpleNamespace(slots=SimpleNamespace(find=lambda: iter(rows)))
        nitrogen = verify(db, expected, True)
        self.assertEqual(len(nitrogen), 18)
        report = {(row["station"], row["date"]): row for row in summarize(nitrogen)}
        self.assertEqual(report["1", "2024-01-01"]["valid_hours"], 18)
        self.assertEqual(report["1", "2024-01-01"]["mean"], "1.250000")
        self.assertEqual(report["1", "2024-01-01"]["status"], "ok")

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


class RecoveryBoundaryTest(unittest.TestCase):
    def clock(self, starts, failure_time, error=AutoReconnect("injected"), overshoot=0):
        now = [0.0]
        def operation():
            starts.append(now[0])
            if len(starts) == 1:
                now[0] = failure_time
                raise error
            return "success"
        clock = SimpleNamespace(monotonic=lambda: now[0],
                                sleep=lambda seconds: now.__setitem__(0, now[0] + seconds + overshoot))
        return clock, operation

    def test_retry_early_reconnect_positive(self):
        starts = []
        clock, operation = self.clock(starts, 1.0)
        with patch.object(pipeline, "time", clock):
            self.assertEqual(pipeline.retry(operation), "success")
        self.assertEqual(starts, [0.0, 3.0])

    def test_retry_deadline_and_sleep_overshoot(self):
        for failure, overshoot in ((89.9, 0), (90.0, 0), (87.0, 2.0)):
            starts = []
            clock, operation = self.clock(starts, failure, overshoot=overshoot)
            with self.subTest(failure=failure, overshoot=overshoot), patch.object(pipeline, "time", clock):
                with self.assertRaises(AutoReconnect):
                    pipeline.retry(operation)
                self.assertEqual(starts, [0.0])

    def test_readback_retries_cursor_loss_only_when_requested(self):
        for readback in (False, True):
            starts = []
            clock, operation = self.clock(starts, 0.1, CursorNotFound("cursor gone", 43))
            with self.subTest(readback=readback), patch.object(pipeline, "time", clock):
                if readback:
                    self.assertEqual(pipeline.retry(operation, readback=True), "success")
                    self.assertEqual(len(starts), 2)
                else:
                    with self.assertRaises(CursorNotFound):
                        pipeline.retry(operation)
                    self.assertEqual(len(starts), 1)

    def test_readback_does_not_retry_integrity_failure(self):
        starts = []
        clock, operation = self.clock(starts, 0.1, ValueError("bad row"))
        with patch.object(pipeline, "time", clock), self.assertRaisesRegex(ValueError, "bad row"):
            pipeline.retry(operation, readback=True)
        self.assertEqual(len(starts), 1)

    def test_manifest_type_and_shape_are_exact(self):
        good = dict(pipeline.MANIFEST, status="complete", count=pipeline.EXPECTED)
        def db(marker):
            return SimpleNamespace(manifests=SimpleNamespace(find_one=lambda _: marker))
        pipeline.require_complete(db(good))
        bad = [dict(good, model=True), dict(good, count=float(pipeline.EXPECTED)),
               dict(good, other="extra"), {k: v for k, v in good.items() if k != "count"}, None]
        for marker in bad:
            with self.subTest(marker=marker), self.assertRaisesRegex(RuntimeError, "No matching completed import"):
                pipeline.require_complete(db(marker))

    def test_verified_snapshot_survives_path_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.zip"
            header = ["PROVINCIA", "MUNICIPIO", "ESTACION", "MAGNITUD", "PUNTO_MUESTREO", "ANO", "MES", "DIA"]
            header += [field for n in range(1, 25) for field in (f"H{n:02}", f"V{n:02}")]
            with ZipFile(path, "w") as archive:
                for index, month in enumerate(pipeline.MONTHS):
                    text = io.StringIO()
                    writer = csv.writer(text, delimiter=";")
                    writer.writerow(header)
                    if index == 0:
                        writer.writerow(["28", "79", "01", "8", "QA", "2024", "1", "1"] + ["1.25", "V"] * 24)
                    archive.writestr(f"Anio24/{month}_mo24.csv", text.getvalue())
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            with patch.object(pipeline, "ARCHIVE", path), patch.object(pipeline, "SHA256", sha):
                snapshot = pipeline.verify_archive()
                path.write_bytes(b"not the verified ZIP")
                slots = list(pipeline.source(snapshot))
                self.assertEqual(len(slots), 24)
                self.assertTrue(all(row["value"] == "1.25" for row in slots))
                with self.assertRaisesRegex(ValueError, "Archive checksum mismatch"):
                    pipeline.verify_archive()


if __name__ == "__main__":
    unittest.main()
