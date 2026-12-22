# Sydney Trains delay predictor

[![tests](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml/badge.svg)](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml)

![Banner](assets/banner.png)

Side note: I made the banner above in Blender, from this project's own numbers. No AI images.

Logs live delays from Transport for NSW's free realtime feed, joins them to the weather, and works out which lines run late and when. The app also shows what the trains are doing right now.

From 11 to 22 December (377,966 readings), the T1 Western ran latest of the T lines: 1.27 minutes behind on average, and 5 or more minutes late 4.0% of the time. The T6 was the most on time at 0.23 minutes. Most readings on every T line are close to zero, and a few very late trains pull the averages up. The app has the newest numbers.

![Average delay by line and hour](assets/delays.png)

## How it works

1. `logger.py` reads the live feed and saves how late each train is. A GitHub Action runs it every 10 minutes and saves to the [data branch](https://github.com/RaulCR-cs/train-delays/tree/data). GitHub skips a lot of short scheduled runs, so each run keeps polling for about 6 hours and then starts the next one itself.
2. `data_io.py` keeps one reading per train per 10 minutes. It also drops ghost trains: some trips sit in the feed at the same stop with the exact same delay for hours (one batch of T7s claimed 45 minutes late for a whole day).
3. `weather.py` pulls hourly rain, temperature and wind for Sydney from Open-Meteo (free, no key).
4. `analyze.py` makes the chart above, compares rainy hours with dry ones, and writes the summary files the app reads.
5. `model.py` tries to predict delays from the line, time and weather. It predicts each of the last 7 days from the days before it. On 16 to 22 December it was off by 1.40 minutes on average, and just guessing that every train is on time was off by 0.83. It caught 4.5% of the trains that were 5 or more minutes late, so it isn't useful yet.
6. A second Action runs the weather, analysis and model every 6 hours or so and commits the results.
7. `live.py` reads the feed when someone opens the app, at most once a minute, for the "Right now" section.

![Delay and rain by hour](assets/weather.png)

Up to 22 December, trains averaged 1.05 minutes late in the 46 rainy hours and 0.98 in the 211 dry ones. That gap is too small to say rain slows them down.

## Run it

```
pip install -r requirements.txt
python logger.py --demo     # test without a key
streamlit run app.py        # the app, from the committed summary files
```

The [app](https://sydney-train-delays.streamlit.app) shows live delays at the top, then the history from the summary. Gaps in the chart just mean nothing got logged then, not that trains were on time. The live part needs the key in the app's secrets as `TFNSW_API_KEY`.

With real data:
1. Sign up at opendata.transport.nsw.gov.au and create an app to get a free API key.
2. Copy `.env.example` to `.env` and paste the key in. Never commit `.env`.
3. Run `python routes.py` once. It downloads the Sydney Trains timetable (about 15 MB) and writes `routes.csv`, which turns the feed's route codes into line names (ESI is the T4, APS is the T8).
4. Run `python logger.py` to log from your own machine (once a minute), or let the GitHub Action do it.
5. Then `python weather.py`, `python analyze.py` and `python model.py`.

For the GitHub Action, add the key as a repo secret called `TFNSW_API_KEY`.

Out of service runs (trains running empty) are left out. Tests: `python -m unittest discover -s tests -t .`

## Project layout
```
logger.py      reads the realtime feed and saves each train's delay
routes.py      turns the feed's route codes into line names (routes.csv)
weather.py     hourly Sydney weather from Open-Meteo (weather.csv)
data_io.py     one reading per train per 10 minutes, ghost trains dropped
analyze.py     charts and the summary files the app reads
model.py       the delay prediction test
live.py        the trains running right now, for the app
app.py         the Streamlit app
banner.webp    a small crop of the banner for the app
.streamlit/    the app's colours and fonts
summary/       small tables the app reads, refreshed every 6 hours or so
tests/         unit tests, run on every push
.github/       logging every 10 minutes, the summary refresh and the tests
assets/        banner and charts
```
Raw readings live on the data branch, not on main.

## What the numbers can't tell you
- The delays are the feed's own estimates. They don't prove when a train actually arrived.
- 136 readings from 24 trains were over 2 hours late. Most were on 15 December, and most of those trains sat at one stop while the delay kept growing. I kept them in, so the app shows the median too.

## Next steps
- [x] Get a key and test the live feed (one snapshot on Dec 11 logged 4,434 stop updates)
- [x] Map route codes to line names (Dec 11, from the timetable's routes.txt)
- [x] Weather, a first model and a Streamlit app (Dec 12)
- [x] Live delays in the app, logging moved fully onto GitHub (Dec 16)
- [ ] Log a few weeks, including weekday peaks and rainy days
- [ ] Compare my numbers with Transport for NSW's published on-time running figures

Data: Transport for NSW Open Data (CC BY 4.0) and Open-Meteo.
