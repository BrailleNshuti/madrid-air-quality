"""Check database and report against a positional parser of the original CSVs."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
import csv
import io
from zipfile import ZipFile

from pipeline import SLOT_FIELDS


def check(db, actual_report, snapshot):
    expected = {}
    nitrogen = defaultdict(list)
    # Parse the same verified immutable bytes independently, by position.
    with ZipFile(io.BytesIO(snapshot)) as archive:
        for name in sorted(archive.namelist()):
            if not name.endswith("_mo24.csv"):
                continue
            with io.TextIOWrapper(archive.open(name), encoding="utf-8-sig") as file:
                reader = csv.reader(file, delimiter=";")
                header = next(reader)
                if header[:8] != ["PROVINCIA", "MUNICIPIO", "ESTACION", "MAGNITUD",
                                   "PUNTO_MUESTREO", "ANO", "MES", "DIA"]:
                    raise ValueError("Independent source header differs")
                for _, _, station, metric, point, year, month, day, *pairs in reader:
                    if int(month) > 6:
                        continue
                    day = date(int(year), int(month), int(day)).isoformat()
                    for i, (value, flag) in enumerate(zip(pairs[::2], pairs[1::2]), 1):
                        key = f"{point}:{day}:{i:02}"
                        if key in expected:
                            raise ValueError(f"Independent duplicate source key: {key}")
                        expected[key] = (point, station, int(metric), day, i, value, flag)
                        if int(metric) == 8:
                            nitrogen[station, day].append(Decimal(value) if flag == "V" else None)
    if len(expected) != 558_528:
        raise ValueError(f"Independent count differs: {len(expected)}")
    valid = sum(row[-1] == "V" for row in expected.values())
    if valid != 549_040:
        raise ValueError(f"Independent valid count differs: {valid}")
    for row in db.slots.find():
        if set(row) != SLOT_FIELDS or type(row["slot"]) is not int or type(row["metric"]) is not int:
            raise ValueError(f"Audit document shape differs at {row.get('_id')}")
        actual = (row["point"], row["station"], row["metric"], row["date"], row["slot"],
                  row["value"], row["flag"])
        unit = "ug/m3" if row["metric"] == 8 else None
        if expected.pop(row["_id"], None) != actual or row["unit"] != unit or row["payload"] != {}:
            raise ValueError(f"Audit differs at {row['_id']}")
    if expected:
        raise ValueError(f"Missing slots: {len(expected)}")
    report = []
    for station in sorted({station for station, _ in nitrogen}):
        for offset in range(182):
            day = (date(2024, 1, 1) + timedelta(days=offset)).isoformat()
            hours = nitrogen.get((station, day), [])
            values = [value for value in hours if value is not None]
            status = "ok" if len(values) >= 18 else ("insufficient" if hours else "absent")
            report.append({"station": station, "date": day, "valid_hours": len(values),
                           "status": status, "mean": f"{sum(values) / len(values):.6f}" if status == "ok" else None})
    counts = Counter(row["status"] for row in report)
    if report != list(actual_report) or counts != {"ok": 4347, "insufficient": 18, "absent": 3}:
        raise ValueError(f"Daily report audit failed: {counts}")
    print("AUDIT PASS: 558528 slots, 549040 valid; 4347 ok, 18 insufficient, 3 absent")
