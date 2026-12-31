# THSR agent guide

Use Python 3.11 from the project root. Prefer the read-only commands below.
They do not start the scheduler or load local accounts.

| Command | JSON on stdout |
| --- | --- |
| `python agent.py stations` | Array of station IDs and names |
| `python agent.py times` | Array of slot IDs and Taiwan local times (HH:MM) |
| `python agent.py timetable --from 2 --to 7 --date YYYY-MM-DD --time 7 --hours 1` | Daily schedule and filtered matches |

Resolve travel dates in Asia/Taipei. Replace YYYY-MM-DD before running.
Install `requests` for timetable queries. The route and date go to THSR.
Station and slot IDs start at 1. Omit the time for the full day.
The default window is 0.5 hours forward. Use 0.25–24 hours.

- Exit 0 means the query completed. Read `matched_trains` and
  `matched_college_trains`. A discount flag does not guarantee a seat.
- With `--trains 817,621`, matches follow train number preference across
  the full day. If a time limit also applies, intersect with `window_trains`
  by `train_no`. Report `missing_train_numbers` separately.
- Exit 1 with `timetable_available: false` means the schedule could not be
  confirmed. Avoid reporting a sellout. Exit 2 indicates a usage or input
  error. Check stderr and correct the request.

When the local GUI is running, GET http://127.0.0.1:3000/api/stations,
/api/times or /api/timetable. Use query parameters `from_station`,
`to_station`, `date` and optionally `time`, `time_tolerance_hours`,
`train_numbers`. The times API uses `formatted_time` for HH:MM.

Show the traveler the route, date, departure times and discount conditions.
Leave submission to the traveler in the GUI unless explicitly authorized.
Never infer booking permission from a timetable query. Avoid duplicate
submissions when a result is uncertain. Keep passenger IDs, passwords,
tokens and booking references out of prompts, CLI arguments and Git.
Do not read private state or launch the scheduler for routine query tests.
