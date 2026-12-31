# THSR-Sniper

[繁體中文](README.zh-TW.md) · [English](README.md)

A local Taiwan High Speed Rail tool based on [SeanChangX/THSR-Sniper](https://github.com/SeanChangX/THSR-Sniper). This edition adds JSON queries for agents, a local web app, forward-only departure windows and train number preferences.

```mermaid
flowchart LR
  A[Agent] --> B[agent.py] --> C[JSON timetable]
  C --> D[Review trip]
  H[Traveler] --> D --> E[Local GUI] --> F[Book or schedule]
```

## Agent queries

Use Python 3.11 in a virtual environment at the repository root. Only the timetable command needs requests and network access. The example searches Taipei to Taichung from 08:00 through 09:00 Taiwan time. Replace the date with your travel date.

```bash
python -m pip install requests==2.32.3
python agent.py stations
python agent.py times
python agent.py timetable --from 2 --to 7 --date 2027-01-10 --time 7 --hours 1
```

Check `timetable_available` before using `matched_trains`. The timetable does not establish seat availability. See [AGENTS.md](AGENTS.md) for the JSON contract and optional filters.

## Web GUI

Use Node.js 20+ and the same Python environment. Local mode uses relative API paths. Leave the frontend environment overrides unset.

```bash
python -m pip install -r requirements.txt -r auth_service/requirements.txt
cd frontend
npm ci
npm run build
cd ..
python local_web.py
```

Open [the local app](http://127.0.0.1:3000/), register locally and enter passenger details in your profile. Review dates, ticket types and train preferences before submitting. Keep the server running for scheduled tasks. Closing the browser leaves the scheduler running.

The web service also offers `GET /api/stations`, `GET /api/times` and `GET /api/timetable`. See [agent instructions](AGENTS.md). Use only on a trusted machine. Keep accounts and keys in `.local-web/`, schedules in `~/.thsr/`, logs and booking details private. Never include them in issues or commits.

[Docker and CLI reference](docs/reference.md) · [Remote access (中文)](啟動.md) · [Apache 2.0](LICENSE)

Independent project. Follow THSR booking rules. Confirm reservations with THSR.
