"""Log Sydney Trains delays from Transport for NSW's realtime feed into SQLite.

Setup: get a free API key at opendata.transport.nsw.gov.au, copy .env.example to .env, paste the key.

  python logger.py --once        # one snapshot
  python logger.py               # every 15 seconds until you stop it (Ctrl+C)
  python logger.py --demo        # no key: logs a fake feed to test the pipeline
"""
import argparse, os, sqlite3, time
import requests
from dotenv import load_dotenv
from google.transit import gtfs_realtime_pb2

URL = "https://api.transport.nsw.gov.au/v2/gtfs/realtime/sydneytrains"
DB = "delays.db"

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS delays (
        polled_at INTEGER, trip_id TEXT, route_id TEXT, stop_id TEXT, stop_seq INTEGER,
        arrival_delay INTEGER, departure_delay INTEGER)""")

def fake_feed():
    f = gtfs_realtime_pb2.FeedMessage(); f.header.gtfs_realtime_version = "2.0"; f.header.timestamp = int(time.time())
    for i, (route, delay) in enumerate([("T1", 120), ("T4", 30), ("T8", 300)]):
        e = f.entity.add(); e.id = str(i)
        tu = e.trip_update; tu.trip.trip_id = f"demo-{i}"; tu.trip.route_id = route
        st = tu.stop_time_update.add(); st.stop_id = "2000331"; st.stop_sequence = 5
        st.arrival.delay = delay; st.departure.delay = delay
    return f.SerializeToString()

def parse(raw):
    feed = gtfs_realtime_pb2.FeedMessage(); feed.ParseFromString(raw)
    for e in feed.entity:
        if not e.HasField("trip_update"): continue
        tu = e.trip_update
        for st in tu.stop_time_update:
            yield (tu.trip.trip_id, tu.trip.route_id, st.stop_id, st.stop_sequence,
                   st.arrival.delay if st.HasField("arrival") else None,
                   st.departure.delay if st.HasField("departure") else None)

def poll(db, key, demo):
    raw = fake_feed() if demo else requests.get(URL, headers={"Authorization": f"apikey {key}"}, timeout=30).content
    now = int(time.time()); rows = [(now, *r) for r in parse(raw)]
    db.executemany("INSERT INTO delays VALUES (?,?,?,?,?,?,?)", rows); db.commit()
    return len(rows)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--once", action="store_true"); ap.add_argument("--demo", action="store_true")
    a = ap.parse_args(); load_dotenv(); key = os.getenv("TFNSW_API_KEY")
    if not key and not a.demo: raise SystemExit("No TFNSW_API_KEY in .env (or use --demo)")
    db = sqlite3.connect(DB); init(db)
    while True:
        print(f"logged {poll(db, key, a.demo)} stop updates")
        if a.once or a.demo: break
        time.sleep(15)

if __name__ == "__main__":
    main()
