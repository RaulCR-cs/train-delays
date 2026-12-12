# Data branch

Raw readings from the logger, one CSV per Sydney day. The "log delays" GitHub Action appends
to these every 10 minutes. The first files were exported from my laptop's database and keep
one reading per train per 10 minutes, the same as the Action collects.

Columns: polled_at (Unix time), trip_id, route_id, stop_id, stop_seq, arrival_delay and
departure_delay (seconds late; negative means early).

Data: Transport for NSW Open Data, CC BY 4.0.
