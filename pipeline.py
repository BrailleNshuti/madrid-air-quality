"""Load Madrid's pinned archive or report from a completed import."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
from zipfile import ZipFile

ARCHIVE = Path(__file__).with_name("data") / "madrid-2024.zip"
SHA256 = "f8b7f3090feafcb9175bcd4187e1cf14cc9c965c0baad3af8fcf9d843d326bcd"
FIRST, END = date(2024, 1, 1), date(2024, 7, 1)
MONTHS = ("ene", "feb", "mar", "abr", "may", "jun")
EXPECTED = 558_528
BATCH_SIZE = 2000
MANIFEST = {"_id": "madrid-h1", "sha256": SHA256, "model": 1}
SLOT_FIELDS = {"_id", "point", "station", "metric", "date", "slot", "value", "flag", "unit", "payload"}


def verify_archive():
    # Reject an unavailable or changed input before modifying a completed manifest.
    with ARCHIVE.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != SHA256:
            raise ValueError("Archive checksum mismatch")


def source():
    verify_archive()
    with ZipFile(ARCHIVE) as archive:
        for month in MONTHS:
            with io.TextIOWrapper(archive.open(f"Anio24/{month}_mo24.csv"), encoding="utf-8-sig") as file:
                for row in csv.DictReader(file, delimiter=";"):
                    day = date(int(row["ANO"]), int(row["MES"]), int(row["DIA"]))
                    if not FIRST <= day < END:
                        raise ValueError(f"Unexpected source date: {day}")
                    point = row["PUNTO_MUESTREO"]
                    for slot in range(1, 25):
                        flag = row[f"V{slot:02}"]
                        value = row[f"H{slot:02}"]
                        if flag not in {"V", "N"} or not Decimal(value).is_finite():
                            raise ValueError(f"Invalid source field: {point} {day} {slot}")
                        yield {
                            "_id": f"{point}:{day}:{slot:02}", "point": point,
                            "station": row["ESTACION"], "metric": int(row["MAGNITUD"]),
                            "date": day.isoformat(), "slot": slot, "value": value,
                            "flag": flag, "unit": "ug/m3" if int(row["MAGNITUD"]) == 8 else None,
                            "payload": {},
                        }


def summarize(rows):
    groups = defaultdict(dict)
    for row in rows:
        day = groups[row["station"], row["date"]]
        slot = row["slot"]
        if type(slot) is not int or not 1 <= slot <= 24 or row["flag"] not in {"V", "N"}:
            raise ValueError(f"Invalid station hour: {row['station']} {row['date']} {slot}")
        if slot in day:
            raise ValueError(f"Overlapping station hour: {row['station']} {row['date']} {slot}")
        day[slot] = row["value"] if row["flag"] == "V" else None
    for station in sorted({station for station, _ in groups}):
        for offset in range((END - FIRST).days):
            day = (FIRST + timedelta(days=offset)).isoformat()
            hours = groups.get((station, day), {})
            values = [Decimal(value) for value in hours.values() if value is not None]
            status = "absent" if not hours else "insufficient"
            mean = None
            if len(values) >= 18:
                status = "ok"
                mean = f"{sum(values) / len(values):.6f}"
            yield {"station": station, "date": day, "valid_hours": len(values),
                   "status": status, "mean": mean}


@contextmanager
def lock(exclusive):
    import fcntl

    with open("/locks/project.lock", "a") as file:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(file, mode | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Import or report in progress") from error
        yield


def retry(operation):
    from pymongo.errors import AutoReconnect

    deadline = time.monotonic() + 90
    while True:
        try:
            return operation()
        except AutoReconnect:
            if time.monotonic() >= deadline:
                raise
            print("MongoDB unavailable; retrying", file=sys.stderr, flush=True)
            time.sleep(2)


def load(db, crash_after, pause_after):
    from pymongo import ReplaceOne

    verify_archive()
    expected = {}
    batch = []
    batches = 0
    retry(lambda: db.manifests.replace_one({"_id": MANIFEST["_id"]},
          dict(MANIFEST, status="running"), upsert=True))
    for row in source():
        key = row["_id"]
        if key in expected:
            raise ValueError(f"Duplicate source key: {key}")
        expected[key] = signature(row)
        batch.append(ReplaceOne({"_id": key}, row, upsert=True))
        if len(batch) == BATCH_SIZE:
            retry(lambda: db.slots.bulk_write(batch, ordered=False))
            batch.clear()
            batches += 1
            if batches == crash_after:
                os._exit(73)
            if batches == pause_after:
                Path("/locks/paused").touch()
                limit = time.monotonic() + 90
                while not Path("/locks/resume").exists():
                    if time.monotonic() >= limit:
                        raise RuntimeError("Outage test did not release its barrier")
                    time.sleep(0.25)
    if batch:
        retry(lambda: db.slots.bulk_write(batch, ordered=False))
    if len(expected) != EXPECTED:
        raise ValueError(f"Unexpected source count: {len(expected)}")
    retry(lambda: verify(db, expected))
    retry(lambda: db.slots.create_index([("metric", 1), ("station", 1), ("date", 1)]))
    retry(lambda: db.manifests.replace_one({"_id": MANIFEST["_id"]},
          dict(MANIFEST, status="complete", count=EXPECTED)))
    print(f"Verified {EXPECTED} slots")


def signature(row):
    return tuple(row[field] for field in ("point", "station", "metric", "date", "slot", "value", "flag", "unit"))


def expected_source():
    expected = {}
    for row in source():
        key = row["_id"]
        if key in expected:
            raise ValueError(f"Duplicate source key: {key}")
        expected[key] = signature(row)
    if len(expected) != EXPECTED:
        raise ValueError(f"Unexpected source count: {len(expected)}")
    return expected


def verify(db, expected, collect_report=False):
    # Verify the exact pinned document shape, typed values and unique IDs. When
    # reporting, collect only fields needed from these same validated rows.
    seen = set()
    nitrogen = []
    for row in db.slots.find():
        key = row.get("_id")
        if (set(row) != SLOT_FIELDS or key in seen or key not in expected
                or type(row["slot"]) is not int or type(row["metric"]) is not int
                or expected[key] != signature(row) or row["payload"] != {}):
            raise ValueError(f"Readback differs at {key}")
        seen.add(key)
        if collect_report and row["metric"] == 8:
            nitrogen.append({field: row[field] for field in ("station", "date", "slot", "value", "flag")})
    if len(seen) != len(expected):
        raise ValueError(f"Readback count differs: {len(seen)}")
    return nitrogen


def require_complete(db):
    if db.manifests.find_one({"_id": MANIFEST["_id"]}) != dict(
        MANIFEST, status="complete", count=EXPECTED
    ):
        raise RuntimeError("No matching completed import")


def main():
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["load", "report", "audit", "count", "demo-sensor"])
    parser.add_argument("--crash-after", type=int)
    parser.add_argument("--pause-after", type=int)
    args = parser.parse_args()
    try:
        with MongoClient("mongodb://mongo:27017", serverSelectionTimeoutMS=2000) as client:
            db = client.madrid
            with lock(args.command in ("load", "demo-sensor")):
                if args.command == "load":
                    load(db, args.crash_after, args.pause_after)
                elif args.command == "demo-sensor":
                    from sensors import store
                    print(store(db, retry))
                elif args.command == "count":
                    print(db.slots.count_documents({}))
                else:
                    require_complete(db)
                    if args.command == "audit":
                        # Verify the independent positional readback before evaluating the report.
                        verify_archive()
                        report = summarize(db.slots.find({"metric": 8}))
                        from audit import check
                        check(db, report)
                    else:
                        # Completion alone does not establish current integrity.
                        # Report only the actual rows captured during verified readback.
                        report = list(summarize(verify(db, expected_source(), True)))
                        print(json.dumps(report, indent=2))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, PyMongoError) as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
