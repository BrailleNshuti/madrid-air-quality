"""Known synthetic noise format; separate from Madrid air-quality slots."""
import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

NOISE_FILE = Path(__file__).with_name("data") / "synthetic-noise.csv"
KIND = "synthetic-noise"
COLLECTION = "extras"
HEADER = ("device_id", "measured_at", "noise_db", "lat", "lon", "battery_pct")
DEVICE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")


def _number(text, field, low=None, high=None):
    if len(text) > 32 or not NUMBER.fullmatch(text):
        raise ValueError(f"Invalid {field}: {text!r}")
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"Invalid {field}: {text!r}") from None
    if not number.is_finite() or (low is not None and number < low) or (high is not None and number > high):
        raise ValueError(f"Invalid {field}: {text!r}")
    return text


def _timestamp(text):
    if not TIMESTAMP.fullmatch(text):
        raise ValueError(f"Invalid measured_at: {text!r}")
    try:
        parsed = datetime.fromisoformat(text)
        # The bundled invented readings did not specify a timezone. The fixture
        # contract explicitly treats naive values as UTC, not the Madrid air data.
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        raise ValueError(f"Invalid measured_at: {text!r}") from None


def load_noise(path=NOISE_FILE):
    """Validate complete input before writing. Unknown/duplicate fields are rejected."""
    docs = {}
    try:
        with open(path, encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file, delimiter=";", strict=True)
            if tuple(next(reader, [])) != HEADER:
                raise ValueError("Invalid synthetic noise header: expected " + ";".join(HEADER))
            for line, row in enumerate(reader, 2):
                if len(row) != len(HEADER):
                    raise ValueError(f"Invalid synthetic noise row {line}: expected six fields")
                device, measured_at, noise, lat, lon, battery = row
                if not DEVICE.fullmatch(device):
                    raise ValueError(f"Invalid device_id at row {line}")
                at = _timestamp(measured_at)
                if not re.fullmatch(r"[0-9]{1,3}", battery) or not 0 <= int(battery) <= 100:
                    raise ValueError(f"Invalid battery_pct at row {line}")
                key = f"{KIND}:{device}:{at}"
                if key in docs:
                    raise ValueError(f"Duplicate source key: {key}")
                docs[key] = {
                    "_id": key, "kind": KIND, "synthetic": True, "point": device, "at": at,
                    "value": _number(noise, "noise_db"), "unit": "dB", "flag": "V",
                    "payload": {"lat": _number(lat, "lat", -90, 90),
                                "lon": _number(lon, "lon", -180, 180),
                                "battery_pct": int(battery)},
                }
    except (UnicodeError, csv.Error) as error:
        raise ValueError("Invalid synthetic noise CSV") from error
    if not docs:
        raise ValueError("Synthetic noise input is empty")
    return docs


def store(db, retry, path=NOISE_FILE):
    from pymongo import ReplaceOne

    expected = load_noise(path)
    collection = getattr(db, COLLECTION)
    # This known fixture owns only its deterministic keys. An input subset or
    # unrelated existing record must not cause partial replacement or deletion.
    found = {doc["_id"]: doc for doc in retry(lambda: list(collection.find({"kind": KIND})))}
    if found.keys() - expected.keys():
        raise ValueError("Unexpected existing synthetic records; inspect before replay")
    collisions = retry(lambda: list(collection.find({"_id": {"$in": list(expected)}})))
    if any(doc.get("kind") != KIND for doc in collisions):
        raise ValueError("Synthetic record key conflicts with another sensor kind")
    retry(lambda: collection.bulk_write(
        [ReplaceOne({"_id": key, "kind": KIND}, doc, upsert=True) for key, doc in expected.items()], ordered=False))
    found = {doc["_id"]: doc for doc in retry(lambda: list(collection.find({"kind": KIND})))}
    if (found != expected or any(type(doc["synthetic"]) is not bool
                                 or type(doc["payload"]["battery_pct"]) is not int
                                 for doc in found.values())):
        raise ValueError("Synthetic sensor readback differs")
    return f"Verified {len(expected)} synthetic noise records"
