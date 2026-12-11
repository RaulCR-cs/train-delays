"""Turn the feed's route codes (APS_1a, ESI...) into line names (T8 Airport & South Line...).

Downloads the Sydney Trains timetable (GTFS static, about 15 MB) with your TfNSW key into
gtfs/, then writes routes.csv: route_id, line, line_name. analyze.py reads routes.csv.

  python routes.py           # download the timetable and write routes.csv
  python routes.py --local   # reuse gtfs/sydneytrains.zip if you already have it

Timetable data: Transport for NSW, CC BY 4.0.
"""
import argparse, csv, io, os, zipfile
import requests
from dotenv import load_dotenv

URL = "https://api.transport.nsw.gov.au/v1/gtfs/schedule/sydneytrains"
ZIP = "gtfs/sydneytrains.zip"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--local", action="store_true"); a = ap.parse_args()
    if not a.local:
        load_dotenv(); key = os.getenv("TFNSW_API_KEY")
        if not key: raise SystemExit("No TFNSW_API_KEY in .env")
        r = requests.get(URL, headers={"Authorization": f"apikey {key}"}, timeout=300); r.raise_for_status()
        os.makedirs("gtfs", exist_ok=True); open(ZIP, "wb").write(r.content)
    text = zipfile.ZipFile(ZIP).read("routes.txt").decode("utf-8-sig")
    rows = [(r["route_id"], r["route_short_name"], r["route_desc"]) for r in csv.DictReader(io.StringIO(text))]
    with open("routes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["route_id", "line", "line_name"]); w.writerows(rows)
    print(f"wrote routes.csv: {len(rows)} routes, {len({r[1] for r in rows})} lines")


if __name__ == "__main__":
    main()
