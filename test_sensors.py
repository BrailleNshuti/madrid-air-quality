import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sensors import KIND, load_noise, store

HEADER = "device_id;measured_at;noise_db;lat;lon;battery_pct\n"
GOOD = "A;2024-01-15T08:00;60.0;40.0;-3.0;90\n"


class SecondSensorTest(unittest.TestCase):
    def fixture(self, body, folder):
        path = Path(folder) / "fixture.csv"
        path.write_text(body, encoding="utf-8", newline="")
        return path

    def test_different_structure_fits_the_same_envelope(self):
        docs = load_noise()
        self.assertEqual(len(docs), 8)
        for doc in docs.values():
            self.assertTrue(doc["synthetic"])
            self.assertEqual(set(doc["payload"]), {"lat", "lon", "battery_pct"})
            self.assertFalse({"slot", "station", "metric"} & set(doc))
            self.assertTrue(doc["at"].endswith("Z"))

    def test_keys_are_deterministic_and_replay_safe(self):
        first, second = load_noise(), load_noise()
        self.assertEqual(first, second)
        self.assertTrue(all(key.startswith(f"{KIND}:") and key == doc["_id"] for key, doc in first.items()))

    def test_malformed_header_rows_fields_and_duplicates(self):
        cases = [HEADER + GOOD.replace("60.0", val) for val in ("loud", "NaN", "Infinity", "6_1.4")]
        cases += [HEADER + GOOD + GOOD, HEADER,
                  HEADER + GOOD.replace("A;", ";"), HEADER + GOOD.replace("A;", "A:1;"),
                  HEADER + GOOD.replace("2024-01-15T08:00", "not-time"),
                  HEADER + GOOD.replace("2024-01-15T08:00", "2026-01-01T12:00+00:60"),
                  HEADER + GOOD.replace("2024-01-15T08:00", "2026-01-01T12:00+01:99"),
                  HEADER + GOOD.replace("2024-01-15T08:00", "2026-01-01T12:00+24:00"),
                  HEADER + GOOD.replace("40.0", "91"), HEADER + GOOD.replace("-3.0", "-181"),
                  HEADER + GOOD.replace(";90", ";-1"), HEADER + GOOD.replace(";90", ";101"),
                  HEADER.replace("lat", "latitude") + GOOD,
                  HEADER.rstrip() + ";noise_db\n" + GOOD.rstrip() + ";99\n",
                  HEADER.rstrip() + ";unknown\n" + GOOD.rstrip() + ";900\n",
                  HEADER + "A;2024-01-15T08:00;60;40\n",
                  HEADER + GOOD + GOOD.replace("60.0", "loud").replace("A;", "B;"),
                  HEADER + GOOD.replace("60.0", "loud").replace("A;", "B;") + GOOD]
        with tempfile.TemporaryDirectory() as folder:
            for i, body in enumerate(cases):
                with self.subTest(case=i), self.assertRaises(ValueError):
                    load_noise(self.fixture(body, folder))

    def test_utc_equivalence_and_conflict(self):
        first = GOOD.replace("2024-01-15T08:00", "2024-01-15T12:00Z")
        same = GOOD.replace("2024-01-15T08:00", "2024-01-15T13:00+01:00")
        different = GOOD.replace("2024-01-15T08:00", "2024-01-15T12:00+01:00")
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(len(load_noise(self.fixture(HEADER + first + different, folder))), 2)
            with self.assertRaisesRegex(ValueError, "Duplicate source key"):
                load_noise(self.fixture(HEADER + first + same, folder))

    def test_bom_crlf_quoted_and_valid_boundaries(self):
        body = "\ufeff" + HEADER.replace("\n", "\r\n")
        body += '"EDGE1";2024-01-15T08:00Z;60;-90;180;0\r\n'
        body += 'EDGE2;2024-01-15T09:00Z;60;90;-180;100\r\n'
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(len(load_noise(self.fixture(body, folder))), 2)

    def test_invalid_or_stale_requires_no_writes(self):
        class Collection:
            def find(self, query):
                return [{"_id": "stale", "kind": KIND}]
            def bulk_write(self, *args, **kwargs):
                raise AssertionError("invalid or stale fixture must not start writing")
        database = SimpleNamespace(extras=Collection())
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                store(database, lambda operation: operation(), self.fixture(HEADER + GOOD + GOOD.replace("60.0", "bad"), folder))
            with self.assertRaisesRegex(ValueError, "Unexpected existing"):
                store(database, lambda operation: operation(), self.fixture(HEADER + GOOD, folder))


    def test_typed_synthetic_readback(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.fixture(HEADER + GOOD, folder)
            expected = next(iter(load_noise(path).values()))
            class Collection:
                def __init__(self, change):
                    self.change = change
                    self.written = False
                def find(self, query):
                    if not self.written:
                        return []
                    doc = copy.deepcopy(expected)
                    if self.change == "flag":
                        doc["synthetic"] = 1
                    elif self.change == "battery":
                        doc["payload"]["battery_pct"] = 90.0
                    return [doc]
                def bulk_write(self, *args, **kwargs):
                    self.written = True
            for change in (None, "flag", "battery"):
                database = SimpleNamespace(extras=Collection(change))
                with self.subTest(change=change):
                    if change is None:
                        self.assertEqual(store(database, lambda operation: operation(), path),
                                         "Verified 1 synthetic noise records")
                    else:
                        with self.assertRaisesRegex(ValueError, "Synthetic sensor readback differs"):
                            store(database, lambda operation: operation(), path)


if __name__ == "__main__":
    unittest.main()
