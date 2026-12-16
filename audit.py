"""Check database and report against a positional parser of the original CSVs."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
import csv
import io
from zipfile import ZipFile

from pipeline import ARCHIVE


def check(db, actual_report):
    expected = {}
    nitrogen = defaultdict(list)
    with ZipFile(ARCHIVE) as archive:
        for name in sorted(archive.namelist()):
            if not name.endswith("_mo24.csv"):
                continue
            with io.TextIOWrapper(archive.open(name), encoding="utf-8-sig") as file:
                reader = csv.reader(file, delimiter=";")
                header = next(reader)
                assert header[:8] == ["PROVINCIA", "MUNICIPIO", "ESTACION", "MAGNITUD",
                                     "PUNTO_MUESTREO", "ANO", "MES", "DIA"]
                for _, _, station, metric, point, year, month, day, *pairs in reader:
                    if int(month) > 6:
                        continue
                    day = date(int(year), int(month), int(day)).isoformat()
                    for i, (value, flag) in enumerate(zip(pairs[::2], pairs[1::2]), 1):
                        key = f"{point}:{day}:{i:02}"
                        assert key not in expected
                        expected[key] = (point, station, int(metric), day, i, Decimal(value), flag)
                        if int(metric) == 8:
                            nitrogen[station, day].append(Decimal(value) if flag == "V" else None)
    if len(expected) != 558_528:
        raise ValueError(f"Independent count differs: {len(expected)}")
    valid = sum(row[-1] == "V" for row in expected.values())
    if valid != 549_040:
        raise ValueError(f"Independent valid count differs: {valid}")
    for row in db.slots.find():
        actual = (row["point"], row["station"], row["metric"], row["date"], row["slot"],
                  Decimal(row["value"]), row["flag"])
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
    if report != actual_report or counts != {"ok": 4347, "insufficient": 18, "absent": 3}:
        raise ValueError(f"Daily report audit failed: {counts}")
    print("AUDIT PASS: 558528 slots, 549040 valid; 4347 ok, 18 insufficient, 3 absent")
