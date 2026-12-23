# Sydney Trains delay predictor

[![tests](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml/badge.svg)](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml)

![Banner](assets/banner.png)

Side note: I made the banner above in Blender, from this project's own numbers. No AI images.

Logs live delays from Transport for NSW's free realtime feed, joins them to the weather, and works out which lines run late and when. The app also shows what the trains are doing right now.

From 11 to 24 December (296,245 readings), the T1 Western ran latest of the T lines: 1.56 minutes behind on average, and 5 or more minutes late 5.6% of the time. The T6 was the most on time at 0.30 minutes. Most readings on every T line are close to zero, and a few very late trains pull the averages up. The app has the newest numbers.

![Average delay by line and hour](assets/delays.png)

## How it works

1. `logger.py` reads the live feed and saves how late each train is. A GitHub Action runs it every 10 minutes and saves to the [data branch](https://github.com/RaulCR-cs/train-delays/tree/data). GitHub skips a lot of short scheduled runs, so each run keeps polling for about 6 hours and then starts the next one itself.
2. `data_io.py` keeps one reading per train per 10 minutes. It also drops ghost rows: trips that sit at the same stop with the exact same delay for more than 2 hours. Most are trips the feed lists hours before they run, showing no delay yet. One batch of T7s claimed 45 minutes late for a whole day. Delays over 12 hours go too, because the feed has the day wrong.
3. `weather.py` pulls hourly rain, temperature and wind for Sydney from Open-Meteo (free, no key). It saves what the weather turned out to be, and the forecast from the day before.
4. `analyze.py` makes the chart above, compares rainy hours with dry ones, and writes the summary files the app reads.
5. `model.py` checks how well delays can be predicted, using only earlier days for each of the last 7. From the line, time and weather forecast alone it does badly: from 18 to 24 December it was off by about 3 minutes on average, and just guessing that every train is on time was off by 1.27. Knowing how late a train is right now works much better (table below).
6. A second Action runs the weather, analysis and model every 6 hours or so and commits the results.
7. `live.py` reads the feed when someone opens the app, at most once a minute, for the "Right now" section.

How far off each guess was for the same train a bit later, in minutes on average, from 18 to 24 December. Only trains on the move are counted.

| Minutes ahead | Every train on time | Same as now | Model |
|---|---|---|---|
| 10 | 0.98 | 0.44 | 0.42 |
| 20 | 1.07 | 0.65 | 0.61 |
| 30 | 1.19 | 0.83 | 0.79 |

Most of the gain comes from just knowing the current delay. The model does a bit better again on average, but it catches slightly fewer of the trains that end up 5 or more minutes late.

![Delay and rain by hour](assets/weather.png)

Up to 24 December, trains averaged 1.37 minutes late in the 52 rainy hours and 1.39 in the 241 dry ones. No sign so far that rain slows them down.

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
weather.py     hourly Sydney weather and forecasts from Open-Meteo
data_io.py     one reading per train per 10 minutes, ghost rows dropped
analyze.py     charts and the summary files the app reads
model.py       the delay prediction tests
live.py        the trains running right now, for the app
app.py         the Streamlit app
banner.webp    a small crop of the banner for the app
.streamlit/    the app's colors and fonts
summary/       small tables the app reads, refreshed every 6 hours or so
tests/         unit tests, run on every push
.github/       logging every 10 minutes, the summary refresh and the tests
assets/        banner and charts
```
Raw readings live on the data branch, not on main.

## What the numbers can't tell you
- The delays are the feed's own estimates. They don't prove when a train actually arrived.
- 131 readings from 21 trains were over 2 hours late, most of them on the evening of 15 December. I kept them in, so the app shows the median too.
- A train listed less than 2 hours before it runs can still count as on time.

## Next steps
- [ ] Log a few weeks, including weekday peaks and rainy days
- [ ] Compare my numbers with Transport for NSW's published on-time running figures

Data: Transport for NSW Open Data (CC BY 4.0) and Open-Meteo.
