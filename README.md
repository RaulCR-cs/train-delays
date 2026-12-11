# Sydney Trains delay predictor

![Banner](assets/banner.png)

Side note: I made the banner above in Blender, from this project's own numbers. No AI images.

Logs live delays from Transport for NSW's free realtime feed, then finds which lines run late and when.

```
pip install -r requirements.txt
python logger.py --demo     # test without a key
```

With real data:
1. Sign up at opendata.transport.nsw.gov.au and create an app to get a free API key.
2. Copy `.env.example` to `.env` and paste the key in. Never commit `.env`.
3. Run `python logger.py` and leave it running, or run `--once` on a schedule.
4. After a few days, run `python analyze.py`.

route_id values are the feed's own IDs. Map them to line names (T1, T4...) with the GTFS static timetable before publishing results.

## Next steps
- [x] Get a key and test the live feed (one snapshot on Dec 11 logged 4,434 stop updates)
- [ ] Log a few days of data
- [ ] Map route IDs to line names
- [ ] Predict delay from line and hour (weather later)
