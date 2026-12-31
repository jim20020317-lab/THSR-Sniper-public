from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests

from .schema import STATION_MAP, TIME_TABLE, _parse_time_table_to_datetime, parse_train_numbers

TIMETABLE_URL = "https://www.thsrc.com.tw/TimeTable/Search"
TIMETABLE_REFERER = "https://www.thsrc.com.tw/ArticleContent/a3b630bb-1066-4352-a1ef-58c7b4e8ef7c"

COLLEGE_DISCOUNT_ID = "68d9fc7b-7330-44c2-962a-74bc47d2ee8a"
EARLY_BIRD_DISCOUNT_ID = "e1b4c4d9-98d7-4c8c-9834-e1d2528750f1"

# Mapping from THSR-Sniper 1-based station IDs (STATION_MAP order) to www.thsrc.com.tw /TimeTable/Search codes
TIMETABLE_STATION_MAP: Dict[int, str] = {
    1: "NanGang",
    2: "TaiPei",
    3: "BanQiao",
    4: "TaoYuan",
    5: "XinZhu",
    6: "MiaoLi",
    7: "TaiZhong",
    8: "ZhangHua",
    9: "YunLin",
    10: "JiaYi",
    11: "TaiNan",
    12: "ZuoYing",
}

CACHE_TTL_AVAILABLE_SECONDS = 1800  # 30 minutes when timetable has trains
CACHE_TTL_EMPTY_SECONDS = 600       # 10 minutes when future date is not yet published

_cache_lock = threading.Lock()
_timetable_cache: Dict[Tuple[int, int, str], Tuple[float, Dict[str, Any]]] = {}


def clear_timetable_cache() -> None:
    """Clear the in-memory timetable cache (mainly for tests)."""
    with _cache_lock:
        _timetable_cache.clear()


def normalize_date(raw_date: str) -> str:
    """Normalize 'YYYY/MM/DD' or 'YYYY-MM-DD' into 'YYYY/MM/DD'."""
    cleaned = (raw_date or "").strip().replace("-", "/")
    dt = datetime.strptime(cleaned, "%Y/%m/%d")
    return dt.strftime("%Y/%m/%d")


def _normalize_train_no(raw: Optional[str]) -> str:
    match = re.search(r"\d{1,4}", str(raw or "").strip())
    if not match:
        return str(raw or "").strip()
    digits = match.group(0)
    return digits.zfill(4) if len(digits) < 4 else digits


def _train_no_key(raw: Optional[str]) -> str:
    match = re.search(r"\d{1,4}", str(raw or "").strip())
    if not match:
        return str(raw or "").strip()
    return str(int(match.group(0)))


def _hhmm_to_minutes(hhmm: Optional[str]) -> Optional[int]:
    if not hhmm:
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", hhmm.strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _minutes_to_hhmm(total_minutes: int) -> str:
    clamped = max(0, min(23 * 60 + 59, int(round(total_minutes))))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def _time_slot_to_minutes(time_idx: Optional[int]) -> Tuple[Optional[int], Optional[str]]:
    if time_idx is None or not (1 <= time_idx <= len(TIME_TABLE)):
        return None, None
    dt = _parse_time_table_to_datetime(TIME_TABLE[time_idx - 1])
    if dt is None:
        return None, None
    mins = dt.hour * 60 + dt.minute
    return mins, f"{dt.hour:02d}:{dt.minute:02d}"


def _parse_train_items(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    trains: List[Dict[str, Any]] = []
    for item in raw_items or []:
        train_no = _normalize_train_no(item.get("TrainNumber"))
        dep = (item.get("DepartureTime") or "").strip()
        arr = (item.get("DestinationTime") or "").strip()
        duration = (item.get("Duration") or "").strip()
        if not train_no or not dep:
            continue

        college_discount: Optional[str] = None
        early_bird_discount: Optional[str] = None
        for disc in item.get("Discount") or []:
            disc_id = (disc.get("Id") or "").strip()
            disc_name = (disc.get("Name") or "").strip()
            disc_val = (disc.get("Value") or "").strip()
            if disc_id == COLLEGE_DISCOUNT_ID or disc_name == "大學生":
                college_discount = disc_val or "大學生優惠"
            elif disc_id == EARLY_BIRD_DISCOUNT_ID or disc_name == "早鳥":
                early_bird_discount = disc_val or "早鳥優惠"

        trains.append(
            {
                "train_no": train_no,
                "departure_time": dep,
                "arrival_time": arr,
                "duration": duration,
                "college_discount": college_discount,
                "early_bird_discount": early_bird_discount,
            }
        )

    trains.sort(key=lambda t: (_hhmm_to_minutes(t["departure_time"]) or 0, t["train_no"]))
    return trains


def fetch_daily_timetable(
    from_station: int,
    to_station: int,
    date: str,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Fetch the full daily timetable (including official college student discounts)
    from THSR's public /TimeTable/Search endpoint with in-memory TTL caching.
    """
    if from_station not in TIMETABLE_STATION_MAP or to_station not in TIMETABLE_STATION_MAP:
        raise ValueError(f"Invalid station IDs: from={from_station}, to={to_station}")
    if from_station == to_station:
        raise ValueError("Departure and arrival stations cannot be the same")

    norm_date = normalize_date(date)
    cache_key = (from_station, to_station, norm_date)
    now = time.time()

    if not force_refresh:
        with _cache_lock:
            cached = _timetable_cache.get(cache_key)
            if cached and cached[0] > now:
                return dict(cached[1])

    payload = {
        "SearchType": "S",
        "Lang": "TW",
        "StartStation": TIMETABLE_STATION_MAP[from_station],
        "EndStation": TIMETABLE_STATION_MAP[to_station],
        "OutWardSearchDate": norm_date,
        "OutWardSearchTime": "00:00",
        "ReturnSearchDate": norm_date,
        "ReturnSearchTime": "00:00",
        "DiscountType": "",
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:137.0) Gecko/20100101 Firefox/137.0",
        "Referer": TIMETABLE_REFERER,
        "X-Requested-With": "XMLHttpRequest",
    }

    try:
        resp = requests.post(TIMETABLE_URL, data=payload, headers=headers, timeout=15)
        resp.raise_for_status()
        body = resp.json()
        if not isinstance(body, dict) or not body.get("success"):
            raise RuntimeError(f"THSR timetable returned unsuccessful response: {body.get('message') if isinstance(body, dict) else 'invalid payload'}")

        raw_items = (body.get("data") or {}).get("DepartureTable", {}).get("TrainItem") or []
        trains = _parse_train_items(raw_items)
        result = {
            "from_station": from_station,
            "to_station": to_station,
            "date": norm_date,
            "timetable_available": len(trains) > 0,
            "total_trains": len(trains),
            "trains": trains,
            "fetched_at": now,
            "error": None,
        }
        ttl = CACHE_TTL_AVAILABLE_SECONDS if trains else CACHE_TTL_EMPTY_SECONDS
        with _cache_lock:
            _timetable_cache[cache_key] = (now + ttl, result)
        return dict(result)
    except Exception as exc:
        return {
            "from_station": from_station,
            "to_station": to_station,
            "date": norm_date,
            "timetable_available": False,
            "total_trains": 0,
            "trains": [],
            "fetched_at": now,
            "error": str(exc),
        }


def query_timetable_summary(
    from_station: int,
    to_station: int,
    date: str,
    time_slot: Optional[int] = None,
    time_tolerance_hours: Optional[float] = 0.5,
    train_numbers: Optional[List[str]] = None,
    train_index: Optional[int] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Query THSR daily timetable and compute window matches, college discount matches,
    nearest college trains, and invalid specified train numbers.
    """
    daily = fetch_daily_timetable(from_station, to_station, date, force_refresh=force_refresh)
    trains: List[Dict[str, Any]] = daily["trains"]
    college_trains = [t for t in trains if t.get("college_discount")]

    parsed_train_numbers = parse_train_numbers(train_numbers) if train_numbers else []
    effective_tol = 0.5 if (time_tolerance_hours is None or time_tolerance_hours <= 0) else float(time_tolerance_hours)
    start_min, window_start = _time_slot_to_minutes(time_slot)
    end_min: Optional[int] = None
    window_end: Optional[str] = None
    if start_min is not None and effective_tol < 24:
        end_min = start_min + int(round(effective_tol * 60))
        window_end = _minutes_to_hhmm(end_min)

    # Filter trains in requested time window (forward-only, matching schema.py)
    if start_min is not None:
        window_trains: List[Dict[str, Any]] = []
        for t in trains:
            dep_min = _hhmm_to_minutes(t.get("departure_time"))
            if dep_min is None:
                continue
            if dep_min < start_min:
                continue
            if end_min is not None and dep_min > end_min:
                continue
            window_trains.append(t)
    else:
        window_trains = list(trains)

    missing_train_numbers: List[str] = []
    non_college_train_numbers: List[str] = []
    if parsed_train_numbers:
        trains_by_key = {_train_no_key(t["train_no"]): t for t in trains}
        matched_trains: List[Dict[str, Any]] = []
        for req_num in parsed_train_numbers:
            tr = trains_by_key.get(req_num)
            if tr is None:
                missing_train_numbers.append(req_num)
            else:
                matched_trains.append(tr)
                if not tr.get("college_discount"):
                    non_college_train_numbers.append(tr["train_no"])
        matched_college_trains = [t for t in matched_trains if t.get("college_discount")]
    elif start_min is not None and train_index is not None:
        after_trains = [
            t for t in trains
            if (_hhmm_to_minutes(t.get("departure_time")) or -1) >= start_min
        ]
        matched_trains = after_trains
        matched_college_trains = [t for t in after_trains if t.get("college_discount")]
    else:
        matched_trains = window_trains
        matched_college_trains = [t for t in window_trains if t.get("college_discount")]

    # Nearest college trains around target start_min (closest earlier + closest later)
    nearest_college_trains: List[Dict[str, Any]] = []
    if start_min is not None and college_trains:
        earlier = [t for t in college_trains if (_hhmm_to_minutes(t.get("departure_time")) or 0) < start_min]
        later_cutoff = end_min if end_min is not None else start_min
        later = [t for t in college_trains if (_hhmm_to_minutes(t.get("departure_time")) or 0) > later_cutoff]
        if earlier:
            nearest_college_trains.append(earlier[-1])
        if later:
            nearest_college_trains.append(later[0])

    return {
        "from_station": daily["from_station"],
        "to_station": daily["to_station"],
        "from_station_name": STATION_MAP[from_station - 1],
        "to_station_name": STATION_MAP[to_station - 1],
        "date": daily["date"],
        "timetable_available": daily["timetable_available"],
        "error": daily["error"],
        "total_trains": daily["total_trains"],
        "window_start": window_start,
        "window_end": window_end,
        "trains": trains,
        "window_trains": window_trains,
        "college_trains": college_trains,
        "matched_trains": matched_trains,
        "matched_college_trains": matched_college_trains,
        "nearest_college_trains": nearest_college_trains,
        "missing_train_numbers": missing_train_numbers,
        "non_college_train_numbers": non_college_train_numbers,
    }


def _format_train_brief(train: Dict[str, Any]) -> str:
    disc = f" {train['college_discount']}" if train.get("college_discount") else ""
    return f"{train['train_no']} ({train['departure_time']}{disc})"


def validate_student_booking(
    from_station: int,
    to_station: int,
    date: str,
    student_cnt: Optional[int],
    class_type: Optional[int] = 0,
    time_slot: Optional[int] = None,
    time_tolerance_hours: Optional[float] = 0.5,
    train_numbers: Optional[List[str]] = None,
    train_index: Optional[int] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]]]:
    """
    Validate whether a student-ticket booking request has eligible college discount trains
    according to THSR's official timetable.

    Fail-open when THSR's timetable is not yet published for far-future dates or unreachable.
    Hard-blocks when the timetable IS published and no eligible college trains match.
    """
    if (student_cnt or 0) <= 0:
        return True, None, None

    if class_type == 1:
        return False, "大學生優惠票僅適用於標準車廂，無法選擇商務車廂。", None

    summary = query_timetable_summary(
        from_station=from_station,
        to_station=to_station,
        date=date,
        time_slot=time_slot,
        time_tolerance_hours=time_tolerance_hours,
        train_numbers=train_numbers,
        train_index=train_index,
    )

    # Fail-open if timetable is unpublished (far-future date) or THSR endpoint is unreachable
    if summary.get("error") or not summary.get("timetable_available"):
        return True, None, summary

    norm_date = summary["date"]
    college_trains = summary["college_trains"]
    matched_college = summary["matched_college_trains"]
    nearest = summary["nearest_college_trains"]

    if train_numbers:
        if summary["missing_train_numbers"]:
            missing_str = ", ".join(summary["missing_train_numbers"])
            return (
                False,
                f"指定車次 {missing_str} 在 {norm_date} 此區間查無行駛班次，已禁止建立無效排程。",
                summary,
            )
        if summary["non_college_train_numbers"]:
            non_col_str = ", ".join(summary["non_college_train_numbers"])
            return (
                False,
                f"指定車次 {non_col_str} 在 {norm_date} 無大學生優惠，已禁止建立學生票排程。請改選具大學生優惠的車次。",
                summary,
            )
        if not matched_college:
            return (
                False,
                f"指定車次在 {norm_date} 均無大學生優惠，已禁止建立學生票排程。",
                summary,
            )
        return True, None, summary

    if not matched_college:
        if not college_trains:
            return (
                False,
                f"{norm_date} 全日此區間皆無大學生優惠車次，已禁止建立無效學生票排程。",
                summary,
            )

        if summary["window_start"]:
            range_label = (
                f"{summary['window_start']}～{summary['window_end']}"
                if summary["window_end"]
                else f"{summary['window_start']} 起"
            )
        else:
            range_label = "所選條件"

        suggestion_trains = nearest if nearest else college_trains[:3]
        suggestion_text = "、".join(_format_train_brief(t) for t in suggestion_trains)
        return (
            False,
            f"{norm_date} {range_label} 區間內無任何大學生優惠車次（當日共 {len(college_trains)} 班大學生優惠，最近班次：{suggestion_text}），已禁止建立無效排程。",
            summary,
        )

    return True, None, summary
