#!/usr/bin/env python3
"""Täglicher Sammler für die Jobsuche-API der Bundesagentur für Arbeit.

Was das Skript pro Lauf tut:
1. Zählt bundesweit die aktiven Anzeigen, die neuen der letzten 1 und 7 Tage
   -> data/daily_counts.csv
   Entfernte Anzeigen pro Tag lassen sich daraus später schätzen:
   entfernt ~ neu - (gesamt_heute - gesamt_gestern)
2. Verfolgt für ein paar eng gefasste Segmente (siehe SEGMENTS) die einzelnen
   Anzeigen-IDs und merkt sich, wann sie zum ersten Mal auftauchen und wann sie
   verschwinden -> data/segments/<name>.json (liefert echte Laufzeiten)

Nur Standardbibliothek, Python 3.9+. Aufruf: python3 collect.py
"""
import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobs"
API_KEY = "jobboerse-jobsuche"
DATA = Path(__file__).parent / "data"
PAUSE = 0.4
PAGE_SIZE = 100
MAX_TRACKED = 5000

ANGEBOTSARTEN = {"arbeit": "1", "ausbildung": "4"}
SEGMENTS = [
    {"name": "sport_koeln_50km", "params": {"was": "Sport", "wo": "Köln", "umkreis": "50"}},
    {"name": "sport_bundesweit", "params": {"was": "Sport"}},
]


def fetch(params):
    url = BASE + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url, headers={"X-API-Key": API_KEY, "User-Agent": "arbeitsmarkt-tracker/0.1"}
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 2:
                raise
            print(f"  Fehler ({exc}), neuer Versuch ...", file=sys.stderr)
            time.sleep(2 * (attempt + 1))


def count(extra):
    data = fetch({"page": 1, "size": 1, **extra})
    time.sleep(PAUSE)
    return int(data.get("maxErgebnisse", 0))


def collect_counts(today):
    path = DATA / "daily_counts.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            done = {(r["date"], r["angebotsart"]) for r in csv.DictReader(f)}
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["date", "angebotsart", "total", "new_1d", "new_7d"])
        for name, code in ANGEBOTSARTEN.items():
            if (today, name) in done:
                print(f"Zählung {name} für {today} existiert schon, übersprungen.")
                continue
            base = {"angebotsart": code}
            row = [
                today,
                name,
                count(base),
                count({**base, "veroeffentlichtseit": "1"}),
                count({**base, "veroeffentlichtseit": "7"}),
            ]
            w.writerow(row)
            print("Zählung:", row)


def fetch_segment_ids(params):
    base = {"angebotsart": "1", **params}
    first = fetch({**base, "page": 1, "size": PAGE_SIZE})
    time.sleep(PAUSE)
    total = int(first.get("maxErgebnisse", 0))
    if total > MAX_TRACKED:
        print(f"  Segment hat {total} Treffer (> {MAX_TRACKED}), bitte enger fassen.")
        return None
    jobs = {}
    page, data = 1, first
    while True:
        for item in data.get("stellenangebote") or []:
            ref = item.get("refnr")
            if not ref:
                continue
            jobs[ref] = {
                "title": item.get("titel") or item.get("beruf"),
                "employer": item.get("arbeitgeber"),
                "ort": (item.get("arbeitsort") or {}).get("ort"),
                "published": item.get("aktuelleVeroeffentlichungsdatum"),
            }
        if len(jobs) >= total or not data.get("stellenangebote"):
            break
        page += 1
        data = fetch({**base, "page": page, "size": PAGE_SIZE})
        time.sleep(PAUSE)
    return jobs


def track_segment(seg, today):
    print(f"Segment {seg['name']} ...")
    try:
        todays = fetch_segment_ids(seg["params"])
    except Exception as exc:
        print(f"  Abgebrochen: {exc}", file=sys.stderr)
        return
    if todays is None:
        return
    path = DATA / "segments" / f"{seg['name']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"active": {}, "removed": {}}
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
    active, removed = state["active"], state["removed"]

    new_ids = [r for r in todays if r not in active and r not in removed]
    gone_ids = [r for r in active if r not in todays]

    for ref in new_ids:
        active[ref] = {**todays[ref], "first_seen": today, "last_seen": today}
    for ref in todays:
        if ref in active:
            active[ref]["last_seen"] = today
    for ref in gone_ids:
        entry = active.pop(ref)
        entry["removed_on"] = today
        removed[ref] = entry

    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print(f"  aktiv: {len(active)}, neu: {len(new_ids)}, verschwunden: {len(gone_ids)}")


def main():
    today = datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()
    collect_counts(today)
    for seg in SEGMENTS:
        track_segment(seg, today)


if __name__ == "__main__":
    main()
