# Sydney Trains delay predictor

![Banner](assets/banner.png)

Side note: I made the banner above in Blender, from this project's own numbers. No AI images.

Logs live delays from Transport for NSW's free realtime feed, then works out which lines run late and when.

```
pip install -r requirements.txt
python logger.py --demo     # test without a key
```

With real data:
1. Sign up at opendata.transport.nsw.gov.au and create an app to get a free API key.
2. Copy `.env.example` to `.env` and paste the key in. Never commit `.env`.
3. Run `python routes.py` once. It downloads the Sydney Trains timetable (about 15 MB) and writes `routes.csv`, which turns the feed's route codes into line names (ESI is the T4, APS is the T8).
4. Run `python logger.py` and leave it running. Every minute it saves one row per train: the next stop and how late the train is right now.
5. After a few days, run `python analyze.py`. It prints each line's average delay and how often it ran 5 or more minutes late, and saves a line by hour grid to `out/delays.png`.

Out of service runs (trains running empty) are left out of the analysis.

## Next steps
- [x] Get a key and test the live feed (one snapshot on Dec 11 logged 4,434 stop updates)
- [x] Map route codes to line names (Dec 11, from the timetable's routes.txt)
- [ ] Log a few days of data (started Dec 11 at 11:16 pm)
- [ ] Predict delay from line and hour (weather later)
