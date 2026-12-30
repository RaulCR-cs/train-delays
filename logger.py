"""log sydney trains delays from the transport for NSW realtime feed into SQLite.

setup: free API key at opendata.transport.nsw.gov.au, copy .env.example to .env, paste the key in.

  python logger.py --once        # one snapshot
  python logger.py               # every 60 seconds until you stop it (Ctrl+C)
  python logger.py --every 30    # your own gap in seconds
  python logger.py --all-stops   # also save the feed's guesses for every later stop
  python logger.py --demo        # no key: logs a fake feed to demo.db, apart from the real readings
  python logger.py --once --csv store/data   # what the github action runs: one poll, added to a daily CSV

by default each poll saves one row per train, its next stop, which has how late it is right now.
the later stops are just predictions and would make the db about 11 times bigger.
"""
import argparse, csv, os, sqlite3, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
from dotenv import load_dotenv
from google.transit import gtfs_realtime_pb2
from google.protobuf.message import DecodeError

URL = "https://api.transport.nsw.gov.au/v2/gtfs/realtime/sydneytrains"
DB = "delays.db"
DEMO_DB = "demo.db"  # made up readings never go in with the real ones
FEED_STALE = 5 * 60  # the whole feed is stamped when it's made. older than this and it has stopped updating

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS delays (
        polled_at INTEGER, trip_id TEXT, route_id TEXT, stop_id TEXT, stop_seq INTEGER,
        arrival_delay INTEGER, departure_delay INTEGER, updated_at INTEGER)""")
    if "updated_at" not in [c[1] for c in db.execute("PRAGMA table_info(delays)")]:  # a db from before
        db.execute("ALTER TABLE delays ADD COLUMN updated_at INTEGER")

def fake_feed():
    f = gtfs_realtime_pb2.FeedMessage(); f.header.gtfs_realtime_version = "2.0"; f.header.timestamp = int(time.time())
    for i, (route, delay) in enumerate([("NSN_1a", 120), ("ESI_1a", 30), ("APS_1a", 300)]):  # real T1, T4 and T8
        e = f.entity.add(); e.id = str(i)
        tu = e.trip_update; tu.trip.trip_id = f"demo-{i}"; tu.trip.route_id = route
        st = tu.stop_time_update.add(); st.stop_id = "2000331"; st.stop_sequence = 5
        st.arrival.delay = delay; st.departure.delay = delay
    return f.SerializeToString()

def parse(raw, all_stops=False):
    feed = gtfs_realtime_pb2.FeedMessage(); feed.ParseFromString(raw)
    for e in feed.entity:
        if not e.HasField("trip_update"): continue
        tu = e.trip_update
        for st in tu.stop_time_update:
            yield (tu.trip.trip_id, tu.trip.route_id, st.stop_id, st.stop_sequence,
                   st.arrival.delay if st.arrival.HasField("delay") else None,
                   st.departure.delay if st.departure.HasField("delay") else None,
                   tu.timestamp)  # when the train last reported, 0 if the feed doesn't say
            if not all_stops: break  # the first listed stop is the next one

HEADER = ["polled_at", "trip_id", "route_id", "stop_id", "stop_seq", "arrival_delay", "departure_delay", "updated_at"]

def save_csv(rows, folder, now):
    """append to one CSV per sydney day, e.g. store/data/2026-12-12.csv"""
    os.makedirs(folder, exist_ok=True)
    day = datetime.fromtimestamp(now, ZoneInfo("Australia/Sydney")).strftime("%Y-%m-%d")
    path = os.path.join(folder, f"{day}.csv"); new = not os.path.exists(path) or not os.path.getsize(path)
    columns = HEADER
    if not new:
        with open(path, newline="") as f:
            columns = next(csv.reader(f))  # a file keeps the columns it started with
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new: w.writerow(HEADER)
        w.writerows(row[:len(columns)] for row in rows)
    return path

def fetch_feed(key, attempts):
    """retry flaky network failures before writing any rows"""
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(URL, headers={"Authorization": f"apikey {key}"}, timeout=30)
            response.raise_for_status()
            return response.content
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as err:
            if attempt == attempts:
                raise
            if err.response is not None and err.response.status_code not in (408, 429, 500, 502, 503, 504):
                raise
            print(f"Feed request {attempt} failed. Retrying.", flush=True)
            time.sleep(5 * attempt)


def poll(db, key, demo, all_stops=False, csv_dir=None, attempts=1):
    if demo:
        raw = fake_feed()
    else:
        raw = fetch_feed(key, attempts)
    feed = gtfs_realtime_pb2.FeedMessage(); feed.ParseFromString(raw)
    now = int(time.time())
    if feed.header.timestamp and now - feed.header.timestamp > FEED_STALE:
        raise ValueError(f"The feed hasn't updated for {(now - feed.header.timestamp) // 60} minutes.")
    rows = [(now, *r) for r in parse(raw, all_stops)]
    if not rows:
        raise ValueError("The feed returned no train updates.")
    if csv_dir:
        save_csv(rows, csv_dir, now)
    else:
        db.executemany("INSERT INTO delays VALUES (?,?,?,?,?,?,?,?)", rows); db.commit()
    return len(rows)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--once", action="store_true"); ap.add_argument("--demo", action="store_true")
    ap.add_argument("--every", type=int, default=60); ap.add_argument("--all-stops", action="store_true")
    ap.add_argument("--csv", metavar="DIR", help="append to a daily CSV in DIR instead of delays.db")
    a = ap.parse_args(); load_dotenv(); key = os.getenv("TFNSW_API_KEY")
    if not key and not a.demo: raise SystemExit("No TFNSW_API_KEY in .env (or use --demo)")
    if a.demo and a.csv: raise SystemExit("--demo makes up readings, so it can't add to the daily CSVs")
    db = None
    if not a.csv:
        db = sqlite3.connect(DEMO_DB if a.demo else DB); init(db)
    while True:
        try:
            count = poll(db, key, a.demo, a.all_stops, a.csv, attempts=3 if a.once else 1)
            print(time.strftime("%H:%M:%S"), f"logged {count} rows", flush=True)
        except (requests.RequestException, DecodeError, ValueError) as err:
            if a.once or a.demo:
                raise SystemExit(f"Poll failed. {err}") from err
            print(time.strftime("%H:%M:%S"), "poll failed:", err, flush=True)
        if a.once or a.demo: break
        time.sleep(a.every)
    if db:
        db.close()

if __name__ == "__main__":
    main()
