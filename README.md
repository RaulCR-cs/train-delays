# Sydney Trains delay predictor

[![tests](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml/badge.svg)](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml)

![Banner](assets/banner.png)

Side note: I made the banner above in Blender, from this project's own numbers. No AI images.

Logs live delays from Transport for NSW's free realtime feed, joins them to the weather, and works out which lines run late and when.

First 13 hours (Friday night and Saturday morning, 15,867 readings): among the Sydney lines, the T2 ran latest, 0.92 minutes behind on average and 5 or more minutes late 7.4% of the time. The T6 was the most on time at 0.33 minutes. It's early days, and the weekday peaks could change this.

![Average delay by line and hour](assets/delays.png)

## How it works

1. `logger.py` reads the GTFS realtime feed (protobuf) and saves each train's next stop and how late it is. On my laptop it runs every minute. A GitHub Action runs it every 10 minutes and appends to a daily CSV on the [data branch](https://github.com/RaulCR-cs/train-delays/tree/data), so logging carries on when the laptop is off.
2. `data_io.py` merges both sources and keeps one reading per train per 10 minutes, so the laptop's extra polls don't count ten times.
3. `weather.py` pulls hourly rain, temperature and wind for Sydney from Open-Meteo (free, no key).
4. `analyze.py` makes the chart above, compares rainy hours with dry ones, and writes the summary files the app reads.
5. `model.py` holds back the latest quarter of the data and predicts it two ways: each line's average delay, and gradient boosted trees on line, hour, day of week and weather. On the first 13 hours the model was off by 1.05 minutes on average and the line average by 1.07, only 2% better, so it isn't learning much yet. It needs weekdays and some rain.
6. A second Action runs the weather, analysis and model every night and commits the results.

![Delay and rain by hour](assets/weather.png)

It hasn't rained in Sydney since logging started, so the rain comparison has nothing to say yet.

## Run it

```
pip install -r requirements.txt
python logger.py --demo     # test without a key
streamlit run app.py        # the app, from the committed summary files
```

The app is also live at https://sydney-train-delays.streamlit.app and updates after each nightly run.

With real data:
1. Sign up at opendata.transport.nsw.gov.au and create an app to get a free API key.
2. Copy `.env.example` to `.env` and paste the key in. Never commit `.env`.
3. Run `python routes.py` once. It downloads the Sydney Trains timetable (about 15 MB) and writes `routes.csv`, which turns the feed's route codes into line names (ESI is the T4, APS is the T8).
4. Run `python logger.py` and leave it running.
5. Then `python weather.py`, `python analyze.py` and `python model.py`.

For the GitHub Action, add the key as a repository secret called `TFNSW_API_KEY`.

### Reliable 10-minute polls
GitHub's own schedule is best effort: runs can start late or be skipped when Actions is busy. To get a poll every 10 minutes anyway, let a free outside cron service start the workflow:

1. Make a [fine-grained token](https://github.com/settings/personal-access-tokens/new) for this repository only, with **Actions: Read and write** and nothing else.
2. On [cron-job.org](https://cron-job.org) (or any cron service), add a job every 10 minutes that sends:
   - `POST https://api.github.com/repos/RaulCR-cs/train-delays/actions/workflows/log.yml/dispatches`
   - headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`
   - body `{"ref":"main"}`
3. A good call gets `204 No Content`. Set a reminder for when the token expires.

The GitHub schedule stays on as a backup, and the workflow skips any run that comes less than 5 minutes after the last poll.

Out of service runs (trains running empty) are left out. Tests: `python -m unittest discover -s tests -t .`

## Project layout
```
logger.py      reads the realtime feed and saves each train's delay
routes.py      turns the feed's route codes into line names (routes.csv)
weather.py     hourly Sydney weather from Open-Meteo (weather.csv)
data_io.py     merges the laptop and GitHub logs, one reading per train per 10 minutes
analyze.py     charts and the summary files the app reads
model.py       the delay prediction test
app.py         the Streamlit app
summary/       small tables the app reads, refreshed every night
tests/         unit tests, run on every push
.github/       logging every 10 minutes, the nightly refresh and the tests
assets/        banner and charts
```
Raw readings live on the data branch, not on main.

## Next steps
- [x] Get a key and test the live feed (one snapshot on Dec 11 logged 4,434 stop updates)
- [x] Map route codes to line names (Dec 11, from the timetable's routes.txt)
- [x] Weather, a first model and a Streamlit app (Dec 12)
- [ ] Log a few weeks, including weekday peaks and rainy days
- [ ] Compare my numbers with Transport for NSW's published on-time running figures

Data: Transport for NSW Open Data (CC BY 4.0) and Open-Meteo.
