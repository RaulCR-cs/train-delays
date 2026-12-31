# Sydney Trains delay predictor

[![tests](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml/badge.svg)](https://github.com/RaulCR-cs/train-delays/actions/workflows/tests.yml)

![Banner](assets/banner.png)

Side note: I made the banner above in Blender, from this project's own numbers. No AI images.

Logs live delays from Transport for NSW's free realtime feed, joins them to the weather, and works out which lines run late and when. The app also shows what the trains are doing right now.

From 11 December to 2:40 pm on 24 December (308,482 readings), the T1 Western ran latest of the T lines: 1.50 minutes behind on average, and 5 or more minutes late 5.1% of the time. The T6 was the most on time at 0.30 minutes. Most readings on every T line are close to zero, and a few very late trains pull the averages up. The app has the newest numbers.

![Average delay by line and hour](assets/delays.png)

## How it works

1. `logger.py` reads the live feed and saves how late each train is. A GitHub Action runs it every 10 minutes and saves to the [data branch](https://github.com/RaulCR-cs/train-delays/tree/data). GitHub skips a lot of short scheduled runs, so each run keeps polling for about 6 hours and then starts the next one itself.
2. `data_io.py` keeps one reading per train per 10 minutes. It also drops ghost rows: trips that sit at the same stop with the exact same delay for more than 2 hours. Most are trips the feed lists hours before they run, showing no delay yet. One batch of T7s claimed 45 minutes late for a whole day. Delays over 12 hours are left out too, because they look like the feed mixing up the day. I haven't checked each one. The raw files still have them.
3. `weather.py` pulls hourly rain, temperature and wind from Open-Meteo (free, no key). It's an estimate from weather models for one point near Observatory Hill, so it can't say what fell on each line. It saves the later estimate of each hour and the forecast from the day before. If Open-Meteo is busy it tries a few times, then keeps the old weather so the train numbers still update.
4. `analyze.py` makes the chart above, compares rainy hours with dry ones, and writes the summary files the app reads.
5. `model.py` checks how well delays can be predicted for each of the last 7 days, using only what was known before that day started. From the line, time and weather forecast alone it does badly. From 18 December to 2:40 pm on 24 December it was off by 3.25 minutes on average, while guessing that every train is on time was off by 1.22. It also called 12,091 readings 5 or more minutes late, and 11,053 of them weren't. Each test day also says how many readings had a forecast.
6. A second Action runs the weather, analysis and model every 6 hours or so and commits the results.
7. `live.py` reads the feed when someone opens the app, about once a minute, for the "Right now" section. It leaves out trains that haven't reported for 15 minutes. The usual figure for each line follows the same rule, so it needs a few days of new readings before it shows up.

The second test asks something else: once you can see how late a train is now, how late will it be a bit later? Its numbers can't be compared with the ones above. How far off each guess was, in minutes on average, from 18 to 24 December. Only trains on the move are counted.

| Minutes ahead | Every train on time | Same as now | Model |
|---|---|---|---|
| 10 | 0.94 | 0.43 | 0.41 |
| 20 | 1.03 | 0.63 | 0.59 |
| 30 | 1.15 | 0.81 | 0.76 |

Most of the gain comes from just knowing the current delay. The model does a bit better again on average, and when it says late it's wrong less often. But it catches fewer of the readings that end up 5 or more minutes late: 71% against 73% at 10 minutes, and 45% against 49% at 30.

The model's figures move a bit between computers, even on the same data. With readings up to 31 December, 21.6% of its late calls 30 minutes ahead were wrong on GitHub's machine and 25.2% on my Windows laptop.

![Delay and rain by hour](assets/weather.png)

Up to 24 December, trains averaged 1.34 minutes late in the 55 hours where the estimate had rain and 1.37 in the 249 without. That gives no sign of a slowdown so far, but it's one estimate for central Sydney and not the rain on each line.

## Run it

```
pip install -r requirements.txt
python logger.py --demo     # test without a key, saves made up trains to demo.db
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
data_io.py     cleans the readings, with the rules the live view shares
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
- Open-Meteo doesn't say when a forecast came out, so I assume it's ready 12 hours after it starts.

## Next steps
- [ ] Log a few weeks, including weekday peaks and rainy days
- [ ] Compare my numbers with Transport for NSW's published on-time running figures

Data: Transport for NSW Open Data (CC BY 4.0) and Open-Meteo.
