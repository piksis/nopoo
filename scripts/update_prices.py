#!/usr/bin/env python3
"""Nord Pool LT kainų atnaujinimas (šaltinis: Elering API).

Ką daro:
  1. Kiekvieną paleidimą parsisiunčia paskutines dienas + rytojų ir sujungia
     su data/history/YYYY.json failais.
  2. Jei trūksta metų failo (pvz., pirmas paleidimas) – automatiškai atsisiunčia
     visą istoriją nuo 2021-01-01.
  3. Perrašo prices.json (vakar + šiandien + rytoj), kurį naudoja
     index.html ir planavimas.html.

Naudojimas:
  python scripts/update_prices.py                 # įprastas atnaujinimas
  python scripts/update_prices.py --backfill      # perkrauti visą istoriją iš naujo
  python scripts/update_prices.py --from 2024-01-01   # perkrauti nuo datos

Kainos saugomos EUR/MWh be PVM (kaip grąžina Elering); PVM pridedamas naršyklėje.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Vilnius")
API = "https://dashboard.elering.ee/api/nps/price"
AREA = "lt"
HISTORY_START = date(2021, 1, 1)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HISTORY_DIR = os.path.join(ROOT, "data", "history")
PRICES_JSON = os.path.join(ROOT, "prices.json")


def iso_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def local_midnight(d):
    return datetime(d.year, d.month, d.day, tzinfo=TZ)


def fetch_range(start_dt, end_dt, retries=4):
    """Grąžina [(timestamp, price), ...] LT zonai tarp start_dt ir end_dt."""
    qs = urllib.parse.urlencode({"start": iso_utc(start_dt), "end": iso_utc(end_dt)})
    url = f"{API}?{qs}"
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "nordpool-lt-pages/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.load(resp)
            if not payload.get("success", True):
                raise RuntimeError(f"API klaida: {payload}")
            rows = (payload.get("data") or {}).get(AREA) or []
            out = []
            for r in rows:
                price = r.get("price")
                ts = r.get("timestamp")
                if price is None or ts is None:
                    continue
                out.append((int(ts), round(float(price), 2)))
            return out
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Nepavyko gauti {url}: {last_err}")


def year_path(year):
    return os.path.join(HISTORY_DIR, f"{year}.json")


def load_year(year):
    path = year_path(year)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    return {int(ts): float(p) for ts, p in doc.get("data", [])}


def save_year(year, mapping):
    os.makedirs(HISTORY_DIR, exist_ok=True)
    rows = [[ts, mapping[ts]] for ts in sorted(mapping)]
    doc = {"year": year, "area": AREA, "unit": "EUR/MWh", "data": rows}
    tmp = year_path(year) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    os.replace(tmp, year_path(year))


def year_of(ts):
    return datetime.fromtimestamp(ts, TZ).year


def merge_rows(rows, cache):
    """Įrašo eilutes į metų žemėlapius; grąžina keitimų aibę (metai)."""
    changed = set()
    for ts, price in rows:
        y = year_of(ts)
        if y not in cache:
            cache[y] = load_year(y)
        if cache[y].get(ts) != price:
            cache[y][ts] = price
            changed.add(y)
    return changed


def daterange_chunks(start, end, days=31):
    cur = start
    while cur <= end:
        nxt = min(end, cur + timedelta(days=days - 1))
        yield cur, nxt
        cur = nxt + timedelta(days=1)


def backfill(start, end, cache):
    changed = set()
    for a, b in daterange_chunks(start, end):
        s = local_midnight(a)
        e = local_midnight(b + timedelta(days=1)) - timedelta(seconds=1)
        rows = fetch_range(s, e)
        changed |= merge_rows(rows, cache)
        print(f"  {a} … {b}: {len(rows)} įrašų")
        time.sleep(0.3)
    return changed


def write_prices_json(cache, today):
    window_start = local_midnight(today - timedelta(days=1)).timestamp()
    window_end = local_midnight(today + timedelta(days=2)).timestamp()
    items = []
    for y in sorted(cache):
        for ts, p in cache[y].items():
            if window_start <= ts < window_end:
                items.append((ts, p))
    items.sort()

    # Rytojaus para turi būti pilna (92–100 intervalų); nepilnos nerodome
    tomorrow_start = local_midnight(today + timedelta(days=1)).timestamp()
    tomorrow_items = [it for it in items if it[0] >= tomorrow_start]
    if tomorrow_items and len(tomorrow_items) < 92:
        print(f"DĖMESIO: rytojaus kainų tik {len(tomorrow_items)} – praleidžiu, kol bus pilnos")
        items = [it for it in items if it[0] < tomorrow_start]
    new_data = [{"timestamp": ts, "price": p} for ts, p in items]

    if os.path.exists(PRICES_JSON):
        try:
            with open(PRICES_JSON, encoding="utf-8") as fh:
                old = json.load(fh)
            if (old.get("data") or {}).get(AREA) == new_data:
                print("prices.json nepasikeitė")
                return False
        except (OSError, ValueError):
            pass

    doc = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "data": {AREA: new_data},
    }
    with open(PRICES_JSON, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    print(f"prices.json atnaujintas ({len(new_data)} įrašų)")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true", help="perkrauti visą istoriją nuo 2021-01-01")
    ap.add_argument("--from", dest="from_date", help="perkrauti istoriją nuo YYYY-MM-DD")
    args = ap.parse_args()

    today = datetime.now(TZ).date()
    tomorrow = today + timedelta(days=1)
    cache = {}
    changed = set()

    # 1) Istorija: pilnas arba dalinis perkrovimas
    if args.backfill or args.from_date:
        start = HISTORY_START if args.backfill else date.fromisoformat(args.from_date)
        start = max(start, HISTORY_START)
        print(f"Perkraunu istoriją {start} … {today}")
        changed |= backfill(start, today, cache)
    else:
        # trūkstami metų failai (pvz., pirmas paleidimas)
        for y in range(HISTORY_START.year, today.year + 1):
            if not os.path.exists(year_path(y)):
                start = max(date(y, 1, 1), HISTORY_START)
                end = min(date(y, 12, 31), today)
                print(f"Trūksta {y} m. failo – siunčiu {start} … {end}")
                changed |= backfill(start, end, cache)

    # 2) Naujausi duomenys (paskutinės 3 dienos + rytojus, jei jau paskelbtas)
    start_dt = local_midnight(today - timedelta(days=3))
    end_dt = local_midnight(tomorrow + timedelta(days=1)) - timedelta(seconds=1)
    rows = fetch_range(start_dt, end_dt)
    print(f"Gauta naujausių įrašų: {len(rows)}")
    if not rows:
        print("KLAIDA: API negrąžino jokių duomenų", file=sys.stderr)
        return 1
    changed |= merge_rows(rows, cache)

    for y in sorted(changed):
        save_year(y, cache[y])
        print(f"data/history/{y}.json išsaugotas ({len(cache[y])} įrašų)")

    # prices.json reikia visų metų, kuriuos apima langas
    for y in {today.year, (today - timedelta(days=1)).year, tomorrow.year}:
        if y not in cache:
            cache[y] = load_year(y)
    write_prices_json(cache, today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
