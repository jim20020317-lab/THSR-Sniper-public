from __future__ import annotations

import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .schema import (
    STATION_MAP,
    TIME_TABLE,
    TicketType,
    _parse_time_table_to_datetime,
    find_closest_train_within_range,
    parse_train_numbers,
)

BASE_URL = "https://irs.thsrc.com.tw"
BOOKING_PAGE_URL = f"{BASE_URL}/IMINT/?locale=tw"
SUBMIT_FORM_URL = (
    "https://irs.thsrc.com.tw/IMINT/;jsessionid={}?wicket:interface=:0:BookingS1Form::IFormSubmitListener"
)
CONFIRM_TRAIN_URL = (
    "https://irs.thsrc.com.tw/IMINT/?wicket:interface=:1:BookingS2Form::IFormSubmitListener"
)
CONFIRM_TICKET_URL = (
    "https://irs.thsrc.com.tw/IMINT/?wicket:interface=:2:BookingS3Form::IFormSubmitListener"
)


def _print_header(title: str) -> None:
    """Print a formatted header with THSR banner."""
    if title == "THSR-Sniper":
        # Display full THSR banner like in CLI
        _print_thsr_banner()
    else:
        # Regular header for other sections
        print(f"\n{'='*60}")
        print(f"  {title}")
        print(f"{'='*60}")


def _print_thsr_banner() -> None:
    """Print the THSR-Sniper banner with colors."""
    # Check if we're in a terminal that supports colors
    if os.environ.get('TERM') and '256' in os.environ.get('TERM', ''):
        # ANSI color codes for 256-color terminals - using THSR theme color #ca4f0f
        thsr_red = '\033[38;5;166m'  # Close to #ca4f0f
        reset = '\033[0m'
        
        banner = f"""{thsr_red}╔══════════════════════════════════════════════════════════════════════════════╗{reset}
{thsr_red}║       ________  _______ ____              _____       _                      ║{reset}
{thsr_red}║      /_  __/ / / / ___// __ \\            / ___/____  (_)___  ___  _____      ║{reset}
{thsr_red}║       / / / /_/ /\\__ \\/ /_/ /  ______    \\__ \\/ __ \\/ / __ \\/ _ \\/ ___/      ║{reset}
{thsr_red}║      / / / __  /___/ / _, _/  /_____/   ___/ / / / / / /_/ /  __/ /          ║{reset}
{thsr_red}║     /_/ /_/ /_//____/_/ |_|            /____/_/ /_/_/ .___/\\___/_/           ║{reset}
{thsr_red}║                                                    /_/                       ║{reset}
{thsr_red}║                                                                              ║{reset}
{thsr_red}║                    Taiwan High Speed Rail Ticket Sniper                      ║{reset}
{thsr_red}║                                                                              ║{reset}
{thsr_red}║    A modern CLI tool for booking THSR tickets with intelligent automation.   ║{reset}
{thsr_red}║    Features automatic captcha recognition and comprehensive booking flow.    ║{reset}
{thsr_red}║                                                                              ║{reset}
{thsr_red}╚══════════════════════════════════════════════════════════════════════════════╝{reset}
        """
        print(banner)
    else:
        # Fallback for terminals without color support
        banner = r"""
╔══════════════════════════════════════════════════════════════════════════════╗
║       ________  _______ ____              _____       _                      ║
║      /_  __/ / / / ___// __ \            / ___/____  (_)___  ___  _____      ║
║       / / / /_/ /\__ \/ /_/ /  ______    \__ \/ __ \/ / __ \/ _ \/ ___/      ║
║      / / / __  /___/ / _, _/  /_____/   ___/ / / / / / /_/ /  __/ /          ║
║     /_/ /_/ /_//____/_/ |_|            /____/_/ /_/_/ .___/\___/_/           ║
║                                                    /_/                       ║
║                                                                              ║
║                    Taiwan High Speed Rail Ticket Sniper                      ║
║                                                                              ║
║    A modern CLI tool for booking THSR tickets with intelligent automation.   ║
║    Features automatic captcha recognition and comprehensive booking flow.    ║
║                                                                              ║
╚══════════════════════════════════════════════════════════════════════════════╝
        """
        print(banner)


def _print_section(title: str) -> None:
    """Print a formatted section header."""
    print(f"\n{'-'*40}")
    print(f"  {title}")
    print(f"{'-'*40}")


def _headers() -> Dict[str, str]:
    import random
    import time
    import uuid
    
    # Generate unique session-like identifiers for each request
    session_id = f"{random.randint(100000, 999999)}_{int(time.time())}"
    device_id = str(uuid.uuid4())[:8]
    browser_version = f"137.{random.randint(0, 9)}"
    
    # Randomize some header values to simulate different users/devices
    windows_versions = ["10.0", "11.0"]
    firefox_versions = [f"137.{random.randint(0, 9)}", f"136.{random.randint(0, 9)}", f"138.{random.randint(0, 9)}"]
    
    selected_windows = random.choice(windows_versions)
    selected_firefox = random.choice(firefox_versions)
    
    return {
        "Host": "irs.thsrc.com.tw",
        "User-Agent": f"Mozilla/5.0 (Windows NT {selected_windows}; Win64; x64; rv:{selected_firefox}) Gecko/20100101 Firefox/{selected_firefox}",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.8,en-US;q=0.5,en;q=0.3",
        "Accept-Encoding": "deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Referer": "https://irs.thsrc.com.tw/IMINT/",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "no-cors",
        # Add session-like headers to make each request appear unique
        "X-Requested-With": "XMLHttpRequest",
        "X-Session-ID": session_id,
        "X-Device-ID": device_id,
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }


def _get_input(prompt: str, default, choices: Optional[List] = None) -> any:
    """Get user input with modern formatting and validation."""
    import sys
    import os
    
    # Check if running in non-interactive mode (API calls or scheduled tasks)
    # Environment variable THSR_NON_INTERACTIVE can be set to force non-interactive mode
    is_non_interactive = (
        os.environ.get('THSR_NON_INTERACTIVE') == '1' or
        os.environ.get('THSR_API_MODE') == '1' or
        (not sys.stdin.isatty() and os.environ.get('THSR_FORCE_INTERACTIVE') != '1')
    )
    
    if is_non_interactive:
        print(f"\nAuto-selecting default for: {prompt}")
        print(f"Using default value: {default}")
        return default
    
    if choices:
        print(f"\n{prompt}")
        # print(f"Available options: {', '.join(map(str, choices))}")
        # print(f"Default: {default}")
    else:
        print(f"\n{prompt}")
        # if default is not None:
        #     print(f"Default: {default}")
    
    try:
        val = input("> ").strip()
    except (EOFError, OSError):
        print(f"No input available, using default: {default}")
        return default
    
    if val == "":
        return default
    
    # Try to convert to the same type as default
    try:
        if default is not None:
            return type(default)(val)
        return val
    except (ValueError, TypeError):
        return val


def _parse_error(soup: BeautifulSoup) -> Optional[str]:
    errors = [e.get_text(strip=True) for e in soup.select("span.feedbackPanelERROR")]
    return "\n".join(errors) if errors else None


def show_station() -> None:
    """Display all available stations in a modern format."""
    _print_header("Available Stations")
    print("ID  | Station Name")
    print("----|-------------")
    for idx, name in enumerate(STATION_MAP, start=1):
        print(f"{idx:2d}  | {name}")
    # print(f"\nTotal: {len(STATION_MAP)} stations")


def show_time_table() -> None:
    """Display all available departure times in a modern format."""
    _print_header("Available Departure Times")
    print("ID  | Time  | ID  | Time  | ID  | Time  | ID  | Time")
    print("----|-------|-----|-------|-----|-------|-----|------")
    
    for i in range(0, len(TIME_TABLE), 4):
        row = []
        for j in range(4):
            idx = i + j
            if idx < len(TIME_TABLE):
                t_str = TIME_TABLE[idx]
                t_int = int(t_str[:-1])
                if t_str.endswith("A") and t_int // 100 == 12:
                    t_int %= 1200
                elif t_int != 1230 and t_str.endswith("P"):
                    t_int += 1200
                formatted_time = f"{t_int:04d}"
                time_str = f"{formatted_time[:-2]}:{formatted_time[-2:]}"
                row.append(f"{idx+1:2d}  | {time_str}")
            else:
                row.append("    |      ")
        print(" | ".join(row))
    
    # print(f"\nTotal: {len(TIME_TABLE)} time slots")


def _find_time_slot_for_minutes(target_minutes: int) -> int:
    """Return the 1-based TIME_TABLE slot ID with the latest time <= target_minutes."""
    best_idx = 1
    for idx, slot_str in enumerate(TIME_TABLE, start=1):
        dt = _parse_time_table_to_datetime(slot_str)
        if dt is None:
            continue
        slot_min = dt.hour * 60 + dt.minute
        if slot_min <= target_minutes:
            best_idx = idx
    return best_idx


def _plan_multi_train_queries(
    from_station: Optional[int],
    to_station: Optional[int],
    date: Optional[str],
    train_numbers: List[str],
    fallback_time_idx: Optional[int] = None,
    cluster_window_minutes: int = 90,
) -> List[Tuple[Optional[int], List[str]]]:
    """
    Build an ordered list of (time_slot_idx, cluster_train_numbers) queries for multi-train targeting.
    - Uses THSR's cached daily timetable to infer each train's scheduled departure time automatically
      so callers never need to supply or adjust `time` when targeting multiple train numbers.
    - Groups nearby trains (within `cluster_window_minutes`) into a single Step-2 query to minimize
      requests while guaranteeing far-apart trains (e.g. 13:04 and 23:03) are all checked in order.
    - Single-train clusters use `time_slot_idx=None` so they run via direct `search-by-trainNo`.
    """
    if len(train_numbers) <= 1:
        return [(None, list(train_numbers))]

    dep_minutes_by_key: Dict[str, int] = {}
    if from_station and to_station and date:
        try:
            from .timetable import _hhmm_to_minutes, _train_no_key, fetch_daily_timetable

            daily = fetch_daily_timetable(int(from_station), int(to_station), str(date))
            for tr in daily.get("trains") or []:
                dep_min = _hhmm_to_minutes(tr.get("departure_time"))
                if dep_min is not None:
                    dep_minutes_by_key[_train_no_key(tr["train_no"])] = dep_min
        except Exception:
            dep_minutes_by_key = {}

    if not dep_minutes_by_key:
        if fallback_time_idx is not None:
            return [(fallback_time_idx, list(train_numbers))]
        return [(None, [tn]) for tn in train_numbers]

    # Cluster trains while strictly preserving user priority order
    plans: List[Tuple[Optional[int], List[str]]] = []
    remaining = list(train_numbers)
    while remaining:
        head = remaining.pop(0)
        head_min = dep_minutes_by_key.get(head)
        if head_min is None:
            plans.append((fallback_time_idx if fallback_time_idx else None, [head]))
            continue

        cluster = [head]
        cluster_min = head_min
        cluster_max = head_min
        still_remaining: List[str] = []
        for tn in remaining:
            tn_min = dep_minutes_by_key.get(tn)
            if tn_min is not None:
                new_min = min(cluster_min, tn_min)
                new_max = max(cluster_max, tn_min)
                if new_max - new_min <= cluster_window_minutes:
                    cluster.append(tn)
                    cluster_min = new_min
                    cluster_max = new_max
                    continue
            still_remaining.append(tn)
        remaining = still_remaining

        if len(cluster) == 1:
            plans.append((None, cluster))
        else:
            plans.append((_find_time_slot_for_minutes(cluster_min), cluster))

    return plans


def run(args) -> Optional[Dict[str, Any]]:
    """Main booking flow with modern interface. Returns structured booking details on success."""
    train_numbers = parse_train_numbers(getattr(args, "train_numbers", None))
    if len(train_numbers) > 1:
        plans = _plan_multi_train_queries(
            from_station=getattr(args, "from_", None),
            to_station=getattr(args, "to", None),
            date=getattr(args, "date", None),
            train_numbers=train_numbers,
            fallback_time_idx=getattr(args, "time", None),
        )
        for idx, (cluster_time_idx, cluster_trains) in enumerate(plans, start=1):
            if len(plans) > 1:
                print(f"\n[ Multi-train group {idx}/{len(plans)}: {', '.join(cluster_trains)} ]")
            result = _run_single_attempt(
                args,
                train_numbers_override=cluster_trains,
                time_idx_override=cluster_time_idx,
            )
            if result is not None:
                return result
        return None

    return _run_single_attempt(args)


def _run_single_attempt(
    args,
    train_numbers_override: Optional[List[str]] = None,
    time_idx_override: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Execute a single THSR booking session attempt."""
    _print_header("THSR-Sniper")
    
    session = requests.Session()
    session.headers.update(_headers())
    session.max_redirects = 20

    # First page
    _print_section("Step 1: Initializing Booking Session")
    print("Connecting to THSR booking system...")
    
    try:
        r = session.get(BOOKING_PAGE_URL, timeout=60)
        r.raise_for_status()
        print("✓ Connected successfully")
    except Exception as e:
        print(f"✗ Connection failed: {e}")
        return None

    # Parse JSESSIONID
    jsession = None
    for c in session.cookies:
        if c.name == "JSESSIONID":
            jsession = c.value
            break
    if not jsession:
        # Fallback try from response cookies
        for c in r.cookies:
            if c.name == "JSESSIONID":
                jsession = c.value
                break
    if not jsession:
        print("✗ Error: Cannot establish session")
        return None

    print("✓ Session established")

    soup = BeautifulSoup(r.text, "html.parser")

    # Security code image
    _print_section("Step 2: Security Verification")
    img_src = soup.select_one("#BookingS1Form_homeCaptcha_passCode").get("src")
    img_url = f"{BASE_URL}{img_src}"
    
    try:
        img_r = session.get(img_url, timeout=60)
        img_r.raise_for_status()
        print("✓ Captcha image downloaded")
    except Exception as e:
        print(f"✗ Failed to download captcha: {e}")
        return None

    _show_image(img_r.content)

    # Build payload
    _print_section("Step 3: Journey Configuration")
    payload = _BookingPayload.default()
    train_numbers = (
        list(train_numbers_override)
        if train_numbers_override is not None
        else parse_train_numbers(getattr(args, "train_numbers", None))
    )
    effective_time_idx = time_idx_override if time_idx_override is not None else getattr(args, "time", None)
    use_train_no_search = len(train_numbers) == 1
    payload.search_by = _parse_search_by(soup, by_train_no=use_train_no_search)
    payload.types_of_trip = _parse_types_of_trip_value(soup)
    
    payload.select_start_station(getattr(args, "from_", None))
    payload.select_dest_station(getattr(args, "to", None))
    
    start_date, end_date = _parse_avail_start_end_date(soup)
    payload.select_date(start_date, end_date, getattr(args, "date", None))
    if use_train_no_search:
        payload.outbound_time = ""
        payload.to_train_id = train_numbers[0]
        print(f"✓ Searching directly by target train number: {train_numbers[0]}")
    else:
        payload.select_time(effective_time_idx)

    # Handle ticket selection logic properly
    adult_cnt = getattr(args, "adult_cnt", None) or 0
    student_cnt = getattr(args, "student_cnt", None) or 0
    child_cnt = getattr(args, "child_cnt", None) or 0
    senior_cnt = getattr(args, "senior_cnt", None) or 0
    disabled_cnt = getattr(args, "disabled_cnt", None) or 0
    
    total_tickets = adult_cnt + student_cnt + child_cnt + senior_cnt + disabled_cnt
    
    if total_tickets == 0:
        # No tickets specified, default to 1 adult ticket
        payload.select_ticket_num(TicketType.Adult, None)
    else:
        # Tickets specified, use explicit counts
        if adult_cnt > 0:
            payload.select_ticket_num(TicketType.Adult, adult_cnt)
        elif total_tickets > 0:
            # If no adult tickets but other types exist, explicitly set adult to 0
            payload.select_ticket_num(TicketType.Adult, 0)
        
        if student_cnt > 0:
            payload.select_ticket_num(TicketType.College, student_cnt)
        
        if child_cnt > 0:
            payload.select_ticket_num(TicketType.Child, child_cnt)
            
        if senior_cnt > 0:
            payload.select_ticket_num(TicketType.Elder, senior_cnt)
            
        if disabled_cnt > 0:
            payload.select_ticket_num(TicketType.Disabled, disabled_cnt)

    payload.select_seat_prefer(getattr(args, "seat_prefer", None))
    payload.select_class_type(getattr(args, "class_type", None))

    payload.input_security_code(img_r.content, not getattr(args, "no_ocr", False))

    # Submit booking request
    _print_section("Step 4: Submitting Booking Request")
    print("Sending booking request...")
    
    try:
        r = session.post(
            SUBMIT_FORM_URL.format(jsession),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=payload.to_form(),
            timeout=60,
        )
        r.raise_for_status()
        print("✓ Booking request submitted")
    except Exception as e:
        print(f"✗ Booking request failed: {e}")
        return

    soup = BeautifulSoup(r.text, "html.parser")
    err = _parse_error(soup)
    if err:
        print(f"✗ Booking error: {err}")
        return

    # Second page (some direct train-number searches jump straight to Step 3 confirmation)
    selected_train: Optional[Dict[str, str]] = None
    fallback_train_no = train_numbers[0] if use_train_no_search else None
    s3_form = soup.select_one("form#BookingS3FormSP, form[action*='BookingS3Form']")
    has_train_list = bool(soup.select("label.result-item"))
    if s3_form and not has_train_list:
        print("✓ Direct train match found, proceeding to final confirmation")
    else:
        _print_section("Step 5: Train Selection")
        train_index = getattr(args, "train_index", None)
        target_time_idx = effective_time_idx
        time_tolerance_hours = getattr(args, "time_tolerance_hours", None)
        if time_tolerance_hours is None:
            time_tolerance_hours = 0.5
        soup, selected_train = _confirm_train_flow(
            session,
            soup,
            train_index,
            target_time_idx,
            tolerance_hours=time_tolerance_hours,
            target_train_numbers=train_numbers,
        )
        if soup is None:
            return None

    # Keep Step 3 page as secondary fallback for journey metadata
    s3_soup = soup

    # Final page
    _print_section("Step 6: Final Confirmation")
    soup = _confirm_ticket_flow(session, soup, args)
    if soup is None:
        return None

    booking_result = _parse_booking_result(
        soup,
        selected_train=selected_train,
        s3_soup=s3_soup,
        fallback_train_no=fallback_train_no,
        fallback_date=payload.outbound_date,
        fallback_class_type=payload.class_type,
    )

    _print_section("Booking Complete")
    _show_result(soup, booking_result=booking_result)
    return booking_result


def _parse_avail_start_end_date(soup: BeautifulSoup) -> Tuple[str, str]:
    elem = soup.select_one(
        "#toTimeInputField, #BookingS1Form_toTimeInputField, input[name='toTimeInputField']"
    )
    if elem is None:
        raise ValueError("Cannot locate outbound date input field (toTimeInputField) on THSR booking page")
    return elem.get("date"), elem.get("limit")


def _parse_types_of_trip_value(soup: BeautifulSoup) -> int:
    elem = soup.select_one("#BookingS1Form_tripCon_typesoftrip")
    sel = elem.select_one("[selected='selected']")
    return int(sel.get("value"))


def _parse_search_by(soup: BeautifulSoup, by_train_no: bool = False) -> str:
    target = "search-by-trainNo" if by_train_no else "search-by-time"
    for tag in soup.select("input[name='bookingMethod']"):
        if tag.get("data-target") == target and tag.get("value"):
            return tag.get("value")
    for tag in soup.select("input[name='bookingMethod']"):
        if tag.has_attr("checked") and tag.get("value"):
            return tag.get("value")
    return "1"


@dataclass
class _BookingPayload:
    start_station: int = 1
    dest_station: int = 12
    search_by: str = "1"
    types_of_trip: int = 0
    outbound_date: str = "2023/10/01"
    outbound_time: str = "08:00"
    security_code: str = "1234"
    seat_prefer: int = 0
    form_mark: str = ""
    class_type: int = 0
    inbound_date: Optional[str] = None
    inbound_time: Optional[str] = None
    to_train_id: Optional[str] = None
    back_train_id: Optional[str] = None
    adult_ticket_num: str = "0F"
    child_ticket_num: str = "0H"
    disabled_ticket_num: str = "0W"
    elder_ticket_num: str = "0E"
    college_ticket_num: str = "0P"

    @staticmethod
    def default() -> "_BookingPayload":
        return _BookingPayload()

    def to_form(self) -> Dict[str, str]:
        d = {
            "selectStartStation": str(self.start_station),
            "selectDestinationStation": str(self.dest_station),
            "bookingMethod": self.search_by,
            "tripCon:typesoftrip": str(self.types_of_trip),
            "toTimeInputField": self.outbound_date,
            "toTimeTable": self.outbound_time,
            "homeCaptcha:securityCode": self.security_code,
            "seatCon:seatRadioGroup": str(self.seat_prefer),
            "BookingS1Form:hf:0": self.form_mark,
            "trainCon:trainRadioGroup": str(self.class_type),
            "ticketPanel:rows:0:ticketAmount": self.adult_ticket_num,
            "ticketPanel:rows:1:ticketAmount": self.child_ticket_num,
            "ticketPanel:rows:2:ticketAmount": self.disabled_ticket_num,
            "ticketPanel:rows:3:ticketAmount": self.elder_ticket_num,
            "ticketPanel:rows:4:ticketAmount": self.college_ticket_num,
        }
        if self.inbound_date:
            d["backTimeInputField"] = self.inbound_date
        if self.inbound_time:
            d["backTimeTable"] = self.inbound_time
        if self.to_train_id is not None:
            d["toTrainIDInputField"] = str(self.to_train_id)
        if self.back_train_id is not None:
            d["backTrainIDInputField"] = str(self.back_train_id)
        return d

    def select_start_station(self, from_idx: Optional[int]) -> None:
        if from_idx is not None:
            self.start_station = int(from_idx)
            return
        show_station()
        inp = _get_input("Select departure station (default: 1):", 1, list(range(1, len(STATION_MAP) + 1)))
        self.start_station = inp if 1 <= inp <= len(STATION_MAP) else 1

    def select_dest_station(self, to_idx: Optional[int]) -> None:
        if to_idx is not None:
            self.dest_station = int(to_idx)
            return
        show_station()
        inp = _get_input("Select arrival station (default: 12):", 12, list(range(1, len(STATION_MAP) + 1)))
        self.dest_station = inp if 1 <= inp <= len(STATION_MAP) else 12

    def _normalize_date(self, s: str) -> Optional[str]:
        try:
            y, m, d = s.split("/")
            y = f"{int(y):04d}"
            m = f"{int(m):02d}"
            d = f"{int(d):02d}"
            return f"{y}/{m}/{d}"
        except Exception:
            return None

    def select_date(self, start_date: str, end_date: str, date_value: Optional[str]) -> None:
        if date_value is None:
                    inp = _get_input(
            f"Select departure date (range: {start_date} to {end_date}, default: {start_date}):",
            start_date,
        )
        else:
            inp = date_value

        norm = self._normalize_date(inp)
        if not norm:
            print(f"Invalid date format, defaulting to {start_date}")
            self.outbound_date = start_date
            return
        
        # If user specified a date, use it even if it's outside the current available range
        # This handles cases where ticket sales haven't opened yet for future dates
        if date_value is not None:
            self.outbound_date = norm
            if not (start_date <= norm <= end_date):
                print(f"Warning: Selected date {norm} is outside current available range ({start_date} to {end_date})")
                print(f"Proceeding with selected date - this may be because ticket sales haven't opened yet")
        else:
            # For interactive mode, still enforce the range
            if start_date <= norm <= end_date:
                self.outbound_date = norm
            else:
                print(f"Invalid date, defaulting to {start_date}")
                self.outbound_date = start_date

    def select_time(self, time_idx: Optional[int]) -> None:
        if time_idx is None:
            show_time_table()
            time_idx = _get_input("Select departure time (default: 10):", 10, list(range(1, len(TIME_TABLE) + 1)))
        if time_idx > len(TIME_TABLE):
            print("Invalid input, defaulting to 10.")
            self.outbound_time = TIME_TABLE[9]
        else:
            self.outbound_time = TIME_TABLE[time_idx - 1]

    def select_ticket_num(self, ticket_type: str, val: Optional[int]) -> None:
        if val is None:
                    val = _get_input(
            f"Select number of {ticket_type} tickets (0-10, default: 1)",
            1,
            list(range(0, 11))
        )
        if val > 10:
            print("Invalid input, defaulting to 1.")
            val = 1
        encoded = f"{val}{ticket_type}"
        if ticket_type == TicketType.Adult:
            self.adult_ticket_num = encoded
        elif ticket_type == TicketType.Child:
            self.child_ticket_num = encoded
        elif ticket_type == TicketType.Disabled:
            self.disabled_ticket_num = encoded
        elif ticket_type == TicketType.Elder:
            self.elder_ticket_num = encoded
        elif ticket_type == TicketType.College:
            self.college_ticket_num = encoded

    def select_seat_prefer(self, prefer: Optional[int]) -> None:
        if prefer is None:
                    prefer = _get_input(
            "Select seat preference (0: any, 1: window, 2: aisle, default: 0):",
            0,
            [0, 1, 2]
        )
        self.seat_prefer = prefer if prefer in (0, 1, 2) else 0

    def select_class_type(self, class_type: Optional[int]) -> None:
        if class_type is None:
                    class_type = _get_input(
            "Select class type (0: standard, 1: business, default: 0):",
            0,
            [0, 1]
        )
        self.class_type = class_type if class_type in (0, 1) else 0

    def input_security_code(self, img_bytes: Optional[bytes] = None, use_ocr: bool = True) -> None:
        """Input security code with OCR auto-recognition and manual fallback."""
        if img_bytes and use_ocr:
            # Try OCR first
            print("\nAttempting automatic captcha recognition...")
            ocr_result = _try_ocr_captcha(img_bytes)
            if ocr_result:
                self.security_code = ocr_result
                return
        
        # Fallback to manual input
        import sys
        import os
        
        is_non_interactive = (
            os.environ.get('THSR_NON_INTERACTIVE') == '1' or
            os.environ.get('THSR_API_MODE') == '1' or
            (not sys.stdin.isatty() and os.environ.get('THSR_FORCE_INTERACTIVE') != '1')
        )
        
        if is_non_interactive:
            print("\nNo stdin available for captcha input, using empty string")
            self.security_code = ""
        else:
            print("\nEnter the security code from the captcha image:")
            try:
                code = input("> ").strip()
                self.security_code = code
            except (EOFError, OSError):
                print("No input available, using empty captcha code")
                self.security_code = ""


def _format_tolerance_label(tolerance_hours: float) -> str:
    if tolerance_hours >= 24:
        return "any time at or after target time"
    if tolerance_hours < 1:
        return f"+{int(round(tolerance_hours * 60))} minutes after target time"
    return f"+{tolerance_hours:g} hours after target time"


def _find_target_train(trains: List[Dict[str, str]], target_train_numbers: List[str]) -> Optional[Dict[str, str]]:
    """Find the highest-priority train matching the user's target train numbers."""
    trains_by_num: Dict[str, Dict[str, str]] = {}
    for tr in trains:
        raw_id = (tr.get("id") or "").strip()
        if not raw_id:
            continue
        try:
            norm_id = str(int(raw_id))
        except ValueError:
            norm_id = raw_id
        if norm_id not in trains_by_num:
            trains_by_num[norm_id] = tr

    for target_num in target_train_numbers:
        if target_num in trains_by_num:
            return trains_by_num[target_num]
    return None


def _confirm_train_flow(
    session: requests.Session,
    soup: BeautifulSoup,
    train_index: Optional[int] = None,
    target_time_idx: Optional[int] = None,
    tolerance_hours: float = 0.5,
    target_train_numbers: Optional[List[str]] = None,
) -> Tuple[Optional[BeautifulSoup], Optional[Dict[str, str]]]:
    alerts = [e.get_text(strip=True) for e in soup.select("ul.alert-body > li")]
    if alerts:
        print("\n".join(alerts))

    trains = _parse_trains(soup)
    if not trains:
        print("✗ Error: No trains available for the selected criteria")
        return None, None
    
    chosen_train: Optional[Dict[str, str]] = None
    if target_train_numbers:
        matched_train = _find_target_train(trains, target_train_numbers)
        if matched_train:
            chosen_train = matched_train
            selected_train = matched_train["form_value"]
            train_id = matched_train["id"]
            depart_time = matched_train["depart"]
            print(f"✓ Auto-selected target train {train_id} at {depart_time}")
        else:
            print(f"✗ Error: Target train(s) {', '.join(target_train_numbers)} not available")
            return None, None
    elif train_index:
        # Use the specified train index
        if train_index < 1 or train_index > len(trains):
            print(f"✗ Error: Train index {train_index} is out of range (1-{len(trains)})")
            return None, None
        chosen_train = trains[train_index - 1]
        selected_train = chosen_train["form_value"]
        train_id = chosen_train["id"]
        print(f"✓ Selected train {train_id} (index {train_index}) automatically")
    elif target_time_idx and target_time_idx >= 1 and target_time_idx <= len(TIME_TABLE):
        # Auto-booking mode: find earliest train within +tolerance_hours at or after target time
        effective_tolerance = tolerance_hours if (tolerance_hours is not None and tolerance_hours > 0) else 0.5
        tolerance_label = _format_tolerance_label(effective_tolerance)
        closest_train = find_closest_train_within_range(
            trains,
            target_time_idx,
            tolerance_hours=effective_tolerance,
        )
        if closest_train:
            chosen_train = closest_train
            selected_train = closest_train["form_value"]
            train_id = closest_train["id"]
            depart_time = closest_train["depart"]
            print(f"✓ Auto-selected earliest train {train_id} at {depart_time} (within {tolerance_label})")
        else:
            print(f"✗ Error: No trains available within {tolerance_label}")
            return None, None
    else:
        # Manual selection
        chosen_train = _select_train(trains)
        selected_train = chosen_train["form_value"]
    
    s2_form = soup.select_one("form#BookingS2Form, form[action*='BookingS2Form']")
    confirm_train_url = (
        urljoin(f"{BASE_URL}/IMINT/", s2_form.get("action"))
        if (s2_form and s2_form.get("action"))
        else CONFIRM_TRAIN_URL
    )
    payload = {"TrainQueryDataViewPanel:TrainGroup": selected_train, "BookingS2Form:hf:0": ""}
    r = session.post(
        confirm_train_url,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=payload,
        timeout=60,
    )
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    err = _parse_error(soup)
    if err:
        print(f"✗ Error: {err}")
        return None, None
    return soup, chosen_train


def _parse_trains(soup: BeautifulSoup) -> List[Dict[str, str]]:
    items = []
    for label in soup.select("label.result-item"):
        inp = label.select_one("input")
        items.append(
            {
                "id": inp.get("querycode"),
                "depart": inp.get("querydeparture"),
                "arrive": inp.get("queryarrival"),
                "travel_time": inp.get("queryestimatedtime"),
                "form_value": inp.get("value"),
                "discount": _parse_discount(label),
            }
        )
    return items


def _parse_discount(label) -> str:
    discounts = []
    p = label.select_one("p.early-bird span")
    if p:
        discounts.append(p.get_text(strip=True))
    p = label.select_one("p.student span")
    if p:
        discounts.append(p.get_text(strip=True))
    return f"({', '.join(discounts)})" if discounts else ""


def _select_train(trains: List[Dict[str, str]]) -> Dict[str, str]:
    for idx, tr in enumerate(trains, start=1):
        print(
            f"{idx:>2}. {int(tr['id']):>4} {tr['depart']:>3}~{tr['arrive']} {tr['travel_time']:>3} {tr['discount']}"
        )
    sel = _get_input("Select a train (default: 1):", 1)
    sel = max(1, min(sel, len(trains)))
    return trains[sel - 1]


def _confirm_ticket_flow(session: requests.Session, soup: BeautifulSoup, args) -> Optional[BeautifulSoup]:
    payload = _ConfirmTicketPayload.default()
    personal_id = payload.input_personal_id(getattr(args, "personal_id", None))
    radio_value, additional_payload = _process_membership(soup, personal_id, getattr(args, "use_membership", None))
    payload.member_radio = radio_value

    form_data = payload.to_form()
    eb = _process_early_bird(soup, personal_id)
    if eb:
        form_data.update(eb)
    if additional_payload:
        form_data.update(additional_payload)

    s3_form = soup.select_one("form#BookingS3FormSP, form[action*='BookingS3Form']")
    confirm_ticket_url = (
        urljoin(f"{BASE_URL}/IMINT/", s3_form.get("action"))
        if (s3_form and s3_form.get("action"))
        else CONFIRM_TICKET_URL
    )
    if s3_form:
        for hidden in s3_form.select("input[type='hidden']"):
            hname = hidden.get("name")
            if hname and hname not in form_data:
                form_data[hname] = hidden.get("value", "")

    print("Processing final confirmation...")
    r = session.post(
        confirm_ticket_url,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=form_data,
        timeout=60,
    )
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    err = _parse_error(soup)
    if err:
        print(f"✗ Error: {err}")
        return None
    return soup


@dataclass
class _ConfirmTicketPayload:
    personal_id: str = ""
    phone_num: str = ""
    member_radio: str = "0"
    form_mark: str = ""
    id_input_radio: int = 0
    diff_over: int = 1
    email: str = ""
    agree: str = "on"
    go_back_m: str = ""
    back_home: str = ""
    tgo_error: int = 1

    @staticmethod
    def default() -> "_ConfirmTicketPayload":
        return _ConfirmTicketPayload()

    def to_form(self) -> Dict[str, str]:
        return {
            "dummyId": self.personal_id,
            "dummyPhone": self.phone_num,
            "TicketMemberSystemInputPanel:TakerMemberSystemDataView:memberSystemRadioGroup": self.member_radio,
            "BookingS3FormSP:hf:0": self.form_mark,
            "idInputRadio": str(self.id_input_radio),
            "diffOver": str(self.diff_over),
            "email": self.email,
            "agree": self.agree,
            "isGoBackM": self.go_back_m,
            "backHome": self.back_home,
            "TgoError": str(self.tgo_error),
        }

    def input_personal_id(self, personal_id: Optional[str]) -> str:
        if personal_id is None:
            import sys
            import os
            
            is_non_interactive = (
                os.environ.get('THSR_NON_INTERACTIVE') == '1' or
                os.environ.get('THSR_API_MODE') == '1' or
                (not sys.stdin.isatty() and os.environ.get('THSR_FORCE_INTERACTIVE') != '1')
            )
            
            if is_non_interactive:
                print("\nNo stdin available, using empty personal ID")
                personal_id = ""
            else:
                print("\nEnter your personal ID number:")
                try:
                    personal_id = input("> ").strip()
                except (EOFError, OSError):
                    print("No input available, using empty personal ID")
                    personal_id = ""
        self.personal_id = personal_id.strip()
        return self.personal_id


def _process_membership(soup: BeautifulSoup, membership_id: str, to_use_membership: Optional[bool]):
    if to_use_membership is None:
        ask = _get_input("Use THSR membership? (y/n, default: n):", "n", ["y", "n", "yes", "no"])
        to_use_membership = str(ask).lower() == "y"

    sel = "#memberSystemRadio1" if to_use_membership else "#memberSystemRadio3"
    elem = soup.select_one(sel)
    membership_radio = elem.get("value")

    add = {}
    if to_use_membership:
        add[
            "TicketMemberSystemInputPanel:TakerMemberSystemDataView:memberSystemRadioGroup:memberShipNumber"
        ] = membership_id
        add[
            "TicketMemberSystemInputPanel:TakerMemberSystemDataView:memberSystemRadioGroup:memberSystemShipCheckBox"
        ] = "on"
    return membership_radio, add


def _process_early_bird(soup: BeautifulSoup, personal_id: str) -> Dict[str, str]:
    items = [e.get_text(strip=True) for e in soup.select(".superEarlyBird")]
    if not items:
        return {}

    def _ask_pid(i: int) -> str:
        while True:
            pid = _get_input(
                f"Enter passenger {i + 1} ID number (cannot be changed later):",
                "",
            )
            if pid:
                return pid
            print("ID should not be empty!")

    early_type = soup.select_one(
        "input[name='TicketPassengerInfoInputPanel:passengerDataView:0:passengerDataView2:passengerDataTypeName']"
    ).get("value")

    form: Dict[str, str] = {
        "TicketPassengerInfoInputPanel:passengerDataView:0:passengerDataView2:passengerDataLastName": "",
        "TicketPassengerInfoInputPanel:passengerDataView:0:passengerDataView2:passengerDataFirstName": "",
        "TicketPassengerInfoInputPanel:passengerDataView:0:passengerDataView2:passengerDataTypeName": early_type,
        "TicketPassengerInfoInputPanel:passengerDataView:0:passengerDataView2:passengerDataIdNumber": _get_input(
            f"Enter passenger ID number (default: {personal_id}):",
            personal_id,
        ),
        "TicketPassengerInfoInputPanel:passengerDataView:0:passengerDataView2:passengerDataInputChoice": "0",
    }

    for i in range(1, len(items)):
        pid = _ask_pid(i)
        prefix = f"TicketPassengerInfoInputPanel:passengerDataView:{i}:passengerDataView2:"
        form[prefix + "passengerDataLastName"] = ""
        form[prefix + "passengerDataFirstName"] = ""
        form[prefix + "passengerDataTypeName"] = early_type
        form[prefix + "passengerDataIdNumber"] = pid
        form[prefix + "passengerDataInputChoice"] = "0"
    return form


def _first_text(soup: Optional[BeautifulSoup], selectors: List[str]) -> Optional[str]:
    """Safely return the first non-empty stripped text matching any CSS selector."""
    if soup is None:
        return None
    for selector in selectors:
        try:
            elem = soup.select_one(selector)
            if elem is not None:
                text = elem.get_text(" ", strip=True)
                if text:
                    return text
        except Exception:
            continue
    return None


def _normalize_train_no(raw: Optional[str]) -> Optional[str]:
    """Normalize a THSR train number to a clean 4-digit string (e.g. '0658', '1321')."""
    if not raw:
        return None
    match = re.search(r"\d{1,4}", str(raw).strip())
    if not match:
        return None
    digits = match.group(0)
    return digits.zfill(4) if len(digits) < 4 else digits


def _extract_train_no_from_soup(soup: Optional[BeautifulSoup]) -> Optional[str]:
    """Extract train number from THSR BookingS3 or BookingS4 HTML."""
    if soup is None:
        return None

    direct = _first_text(
        soup,
        [
            "#setTrainCode0",
            "[id^='setTrainCode']",
            "span.train-code",
            "p.train-code",
            ".train-code",
            "#trainCode",
            ".train-number",
            ".train-id",
        ],
    )
    norm = _normalize_train_no(direct)
    if norm:
        return norm

    # Fallback: search within ticket summary containers for '車次 0658' / 'Train 0658'
    containers = soup.select(".ticket-card, .info-section, .journey-info, .booking-info, table.table-summary")
    if not containers:
        containers = [soup]
    for container in containers:
        text = container.get_text(" ", strip=True)
        match = re.search(r"(?:車次|Train\s*(?:No\.?|Code)?)\s*[:：#]?\s*(\d{3,4})", text, re.IGNORECASE)
        if match:
            return _normalize_train_no(match.group(1))
    return None


def _normalize_booking_date(parsed_date: Optional[str], fallback_date: Optional[str]) -> Optional[str]:
    """Normalize THSR result date (which may omit the year, e.g. '12/27') into 'YYYY/MM/DD'."""
    if not parsed_date:
        return fallback_date

    cleaned = parsed_date.strip().replace("-", "/")
    full_match = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", cleaned)
    if full_match:
        y, m, d = full_match.groups()
        return f"{int(y):04d}/{int(m):02d}/{int(d):02d}"

    md_match = re.search(r"(\d{1,2})/(\d{1,2})", cleaned)
    if md_match:
        m, d = int(md_match.group(1)), int(md_match.group(2))
        if fallback_date:
            fb_match = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", fallback_date.replace("-", "/"))
            if fb_match:
                fb_y = int(fb_match.group(1))
                return f"{fb_y:04d}/{m:02d}/{d:02d}"
        return f"{m:02d}/{d:02d}"

    return cleaned


def _compute_travel_time(departure_time: Optional[str], arrival_time: Optional[str]) -> Optional[str]:
    """Compute 'H:MM' duration from 'HH:MM' departure and arrival times."""
    if not departure_time or not arrival_time:
        return None
    dep_match = re.fullmatch(r"(\d{1,2}):(\d{2})", departure_time.strip())
    arr_match = re.fullmatch(r"(\d{1,2}):(\d{2})", arrival_time.strip())
    if not dep_match or not arr_match:
        return None
    dep_min = int(dep_match.group(1)) * 60 + int(dep_match.group(2))
    arr_min = int(arr_match.group(1)) * 60 + int(arr_match.group(2))
    diff = arr_min - dep_min
    if diff < 0:
        diff += 24 * 60
    if diff == 0 or diff > 12 * 60:
        return None
    return f"{diff // 60}:{diff % 60:02d}"


def _extract_seats(soup: BeautifulSoup) -> List[str]:
    """Extract seat labels cleanly from BookingS4 HTML."""
    seats = [
        s.get_text(strip=True)
        for s in soup.select("div.seat-label span")
        if not s.find("span") and s.get_text(strip=True)
    ]
    if not seats:
        seats = [
            d.get_text(" ", strip=True)
            for d in soup.select("div.seat-label")
            if d.get_text(strip=True)
        ]
    return list(dict.fromkeys(seats))


def _extract_passengers(soup: BeautifulSoup) -> Optional[str]:
    """Extract ticket/passenger breakdown from BookingS4 HTML."""
    accordion = soup.select_one("div.uk-accordion-content")
    if accordion is None:
        return None
    spans = [
        s.get_text(strip=True)
        for s in accordion.select("span")
        if not s.find("span") and s.get_text(strip=True)
    ]
    unique_spans = list(dict.fromkeys(spans))
    if unique_spans:
        return "、".join(unique_spans)
    text = accordion.get_text(" ", strip=True)
    return text or None


def _extract_discount(soup: BeautifulSoup, selected_train: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Extract discount info (e.g. early bird or college student discount) if any."""
    if selected_train:
        raw_discount = (selected_train.get("discount") or "").strip()
        if raw_discount:
            cleaned = raw_discount.strip("()（） ").strip()
            if cleaned:
                return cleaned

    discounts: List[str] = []
    for selector in ["p.early-bird span", "p.student span", ".early-bird", ".student-discount", ".discount-tag"]:
        for elem in soup.select(selector):
            text = elem.get_text(strip=True)
            if text and text not in discounts:
                discounts.append(text)
    return "、".join(discounts) if discounts else None


def _parse_booking_result(
    soup: BeautifulSoup,
    selected_train: Optional[Dict[str, str]] = None,
    s3_soup: Optional[BeautifulSoup] = None,
    fallback_train_no: Optional[str] = None,
    fallback_date: Optional[str] = None,
    fallback_class_type: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Parse structured booking details safely from the THSR confirmation page and prior step context."""
    pnr = _first_text(soup, ["p.pnr-code span", ".pnr-code span", ".pnr-code"])
    if not pnr:
        return None
    pnr = re.sub(r"\033\[[0-9;]*m", "", pnr).strip()

    train_no = (
        _extract_train_no_from_soup(soup)
        or _extract_train_no_from_soup(s3_soup)
        or _normalize_train_no((selected_train or {}).get("id"))
        or _normalize_train_no(fallback_train_no)
    )

    parsed_date = _first_text(soup, ["span.date span", ".date span", "#setTrainDate0"]) or _first_text(
        s3_soup, ["span.date span", ".date span", "#setTrainDate0"]
    )
    date = _normalize_booking_date(parsed_date, fallback_date)

    departure_time = (
        _first_text(soup, ["#setTrainDeparture0", "[id^='setTrainDeparture']"])
        or _first_text(s3_soup, ["#setTrainDeparture0", "[id^='setTrainDeparture']"])
        or ((selected_train or {}).get("depart") or None)
    )
    arrival_time = (
        _first_text(soup, ["#setTrainArrival0", "[id^='setTrainArrival']"])
        or _first_text(s3_soup, ["#setTrainArrival0", "[id^='setTrainArrival']"])
        or ((selected_train or {}).get("arrive") or None)
    )
    travel_time = (
        ((selected_train or {}).get("travel_time") or None)
        or _compute_travel_time(departure_time, arrival_time)
    )

    departure_station = _first_text(soup, ["p.departure-stn span", ".departure-stn span", ".departure-stn"]) or _first_text(
        s3_soup, ["p.departure-stn span", ".departure-stn span", ".departure-stn"]
    )
    arrival_station = _first_text(soup, ["p.arrival-stn span", ".arrival-stn span", ".arrival-stn"]) or _first_text(
        s3_soup, ["p.arrival-stn span", ".arrival-stn span", ".arrival-stn"]
    )

    price = _first_text(soup, ["#setTrainTotalPriceValue"]) or _first_text(s3_soup, ["#setTrainTotalPriceValue"])
    payment_deadline = _first_text(
        soup,
        ["span.status-unpaid span:nth-child(3)", ".status-unpaid span:nth-child(3)", "span.status-unpaid"],
    )

    seats = _extract_seats(soup)
    passengers = _extract_passengers(soup)
    seat_class = _first_text(soup, ["p.info-data span", ".info-data span"])
    if not seat_class and fallback_class_type in (0, 1):
        seat_class = "商務車廂" if fallback_class_type == 1 else "標準車廂"

    discount = _extract_discount(soup, selected_train=selected_train)

    return {
        "pnr": pnr,
        "train_no": train_no,
        "date": date,
        "departure_time": departure_time,
        "arrival_time": arrival_time,
        "travel_time": travel_time,
        "departure_station": departure_station,
        "arrival_station": arrival_station,
        "seats": seats,
        "seat_class": seat_class,
        "passengers": passengers,
        "price": price,
        "payment_deadline": payment_deadline,
        "discount": discount,
    }


def _show_result(soup: BeautifulSoup, booking_result: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Display booking result in a modern, formatted way without failing on optional fields."""
    _print_header("Booking Successful!")

    details = booking_result or _parse_booking_result(soup) or {}
    pnr = details.get("pnr") or "Unknown"

    # Use bright colors for PNR code
    if os.environ.get('TERM') and '256' in os.environ.get('TERM', ''):
        bright_green = '\033[38;5;46m'  # Bright green
        bright_yellow = '\033[38;5;226m'  # Bright yellow
        bold = '\033[1m'
        reset = '\033[0m'

        print(f"\n{bold}{bright_yellow}PNR Code: {bright_green}{pnr}{reset}")
        print("   Use this code for payment and ticket pickup")
    else:
        print(f"\nPNR Code: {pnr}")
        print("   Use this code for payment and ticket pickup")

    # Price and Payment
    if details.get("price"):
        print(f"\nPrice: {details['price']}")
    if details.get("payment_deadline"):
        print(f"   Payment due by: {details['payment_deadline']}")

    # Journey Details
    print(f"\nJourney Details:")
    print("   " + "─" * 40)

    if details.get("train_no"):
        print(f"   Train: {details['train_no']}")
    if details.get("date"):
        print(f"   Date: {details['date']}")
    if details.get("departure_time") or details.get("arrival_time"):
        dep = details.get("departure_time") or "?"
        arr = details.get("arrival_time") or "?"
        duration_suffix = f" ({details['travel_time']})" if details.get("travel_time") else ""
        print(f"   Time: {dep} ~ {arr}{duration_suffix}")
    if details.get("departure_station"):
        print(f"   From: {details['departure_station']}")
    if details.get("arrival_station"):
        print(f"   To: {details['arrival_station']}")

    # Ticket Details
    if details.get("seat_class"):
        print(f"   Class: {details['seat_class']}")
    if details.get("passengers"):
        print(f"   Passengers: {details['passengers']}")
    if details.get("seats"):
        print(f"   Seats: {', '.join(details['seats'])}")
    if details.get("discount"):
        print(f"   Discount: {details['discount']}")

    print("\n" + "─" * 50)
    print("Next Steps:")
    print("   1. Complete payment using the PNR code")
    print("   2. Collect your ticket at the station or phone app")
    print("   3. Enjoy your journey!")
    return details or None


# Global OCR model instance for reuse
_ocr_model_cache = None


def _get_ocr_model():
    """Get cached OCR model instance, initialize if needed."""
    global _ocr_model_cache
    
    if _ocr_model_cache is not None:
        return _ocr_model_cache
    
    try:
        # Suppress TensorFlow logging for cleaner output
        import logging
        os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'  # Suppress TF messages
        logging.getLogger('tensorflow').setLevel(logging.ERROR)
        
        # Handle both development and PyInstaller bundled environments
        if getattr(sys, 'frozen', False):
            # Running in PyInstaller bundle
            bundle_dir = Path(sys._MEIPASS)
            sys.path.append(str(bundle_dir / "thsr_ocr"))
            model_path = str(bundle_dir / "thsr_ocr" / "thsr_prediction_model_250827.keras")
        else:
            # Running in development
            sys.path.append(str(Path(__file__).parent.parent / "thsr_ocr"))
            model_path = str(Path(__file__).parent.parent / "thsr_ocr" / "thsr_prediction_model_250827.keras")
        
        if not os.path.exists(model_path):
            print("[ OCR model not found ]")
            return None
        
        from test_model import CaptchaModelTester
        _ocr_model_cache = CaptchaModelTester(model_path)
        return _ocr_model_cache
        
    except Exception as e:
        print(f"[ OCR model initialization failed: {e} ]")
        return None


def _try_ocr_captcha(img_bytes: bytes, max_attempts: int = 3) -> Optional[str]:
    """Try to recognize captcha using OCR model with retry mechanism."""
    try:
        # Get cached model instance
        tester = _get_ocr_model()
        if tester is None:
            return None
        
        # Import image processor
        if getattr(sys, 'frozen', False):
            # Running in PyInstaller bundle
            bundle_dir = Path(sys._MEIPASS)
            sys.path.append(str(bundle_dir / "thsr_ocr"))
        else:
            # Running in development
            sys.path.append(str(Path(__file__).parent.parent / "thsr_ocr"))
        
        from datasets.image_processor import process_image
        
        # Create temporary file for the captcha image
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as temp_file:
            temp_file.write(img_bytes)
            temp_image_path = temp_file.name
        
        try:
            for attempt in range(max_attempts):
                try:
                    if attempt == 0:
                        # print("Recognizing captcha...")
                        pass
                    else:
                        print(f"[ Retry attempt {attempt + 1}/{max_attempts} ]")
                    
                    # Process image using the same processor as training  
                    # Suppress image processing output for cleaner CLI
                    import warnings
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        processed_img = process_image(
                            temp_image_path,
                            target_size=(160, 50),  # Model input size
                            mode='balanced',  # Use balanced processing mode
                            preview=False
                        )
                    
                    # Save processed image for prediction
                    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as processed_file:
                        processed_img.save(processed_file.name, 'JPEG', quality=95)
                        processed_path = processed_file.name
                    
                    try:
                        # Predict using OCR model
                        prediction = tester.predict_image(processed_path)
                        
                        if prediction and len(prediction.strip()) >= 3:  # Basic validation
                            print(f"✓ OCR success: [{prediction}]")
                            return prediction.strip()
                        else:
                            print(f"✗ OCR failed, result too short: [{prediction}]")
                    
                    finally:
                        # Clean up processed image
                        try:
                            os.unlink(processed_path)
                        except:
                            pass
                            
                except Exception as e:
                    print(f"✗ OCR attempt {attempt + 1} failed: {e}")
                    if attempt == max_attempts - 1:
                        print("✗ All OCR attempts failed, fallback to manual input")
            
            return None
            
        finally:
            # Clean up temporary image
            try:
                os.unlink(temp_image_path)
            except:
                pass
                
    except ImportError as e:
        print(f"   OCR dependencies unavailable, fallback to manual input")
        return None
    except Exception as e:
        print(f"   OCR initialization failed, fallback to manual input")
        return None


def _show_image(img_bytes: bytes) -> None:
    """Save and display captcha image information."""
    # Use platform-independent temporary directory
    temp_dir = tempfile.gettempdir()
    file_name = os.path.join(temp_dir, "thsr_captcha.jpg")
    
    with open(file_name, "wb") as f:
        f.write(img_bytes)
    
    print(f"\n[ Security Verification Required ]")
    print(f"Captcha image saved to: {file_name}")
