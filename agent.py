"""Read-only THSR queries for agents. No account, scheduler or web server needed."""

import argparse
import json
import sys

from thsr_py.schema import STATION_MAP, TIME_TABLE, _parse_time_table_to_datetime, parse_train_numbers


def query(args):
    if args.command == "stations":
        return [{"id": i, "name": name} for i, name in enumerate(STATION_MAP, 1)]
    if args.command == "times":
        return [
            {"id": i, "time": _parse_time_table_to_datetime(slot).strftime("%H:%M")}
            for i, slot in enumerate(TIME_TABLE, 1)
        ]
    if args.origin == args.destination:
        raise ValueError("Choose different stations")
    if not 0.25 <= args.hours <= 24:
        raise ValueError("Expected 0.25 to 24 hours")
    from thsr_py.timetable import query_timetable_summary

    return query_timetable_summary(
        args.origin, args.destination, args.date, time_slot=args.time,
        time_tolerance_hours=args.hours,
        train_numbers=parse_train_numbers(args.trains) if args.trains else None,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("stations")
    commands.add_parser("times")
    timetable = commands.add_parser("timetable")
    stations = range(1, len(STATION_MAP) + 1)
    timetable.add_argument("--from", dest="origin", type=int, choices=stations, required=True)
    timetable.add_argument("--to", dest="destination", type=int, choices=stations, required=True)
    timetable.add_argument("--date", required=True, metavar="YYYY-MM-DD")
    timetable.add_argument("--time", type=int, choices=range(1, len(TIME_TABLE) + 1))
    timetable.add_argument("--hours", type=float, default=0.5, help="Forward window from --time")
    timetable.add_argument("--trains", help="Comma-separated train numbers")
    args = parser.parse_args()
    try:
        result = query(args)
    except (ValueError, ImportError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result))
    return int(isinstance(result, dict) and not result["timetable_available"])


if __name__ == "__main__":
    sys.exit(main())
