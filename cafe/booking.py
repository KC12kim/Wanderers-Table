"""Reservation business rules for The Wanderer's Table.

Pure functions only (no Flask, no database) so the rules are easy to test.

Times are handled as "offsets": minutes since the restaurant opens at 10:00 AM.
The restaurant is open 10:00 AM - 11:00 PM, so valid offsets run from 0 (10:00 AM)
to 780 (11:00 PM).

The restaurant has 10 tables. Each table comes with 4 chairs and can take up to
2 more (6 max) for a fee. Guests beyond the included chairs are given
additional chairs automatically (and charged for them). Regular bookings take 1-2 tables and share the room;
an event books the whole restaurant.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone

MANILA = timezone(timedelta(hours=8), "Asia/Manila")

OPEN_MINUTE = 10 * 60          # 10:00 AM as minutes since midnight
CLOSE_OFFSET = 13 * 60         # 11:00 PM is 780 minutes after opening
MAX_DAYS_AHEAD = 180

TOTAL_TABLES = 10                          # tables in the restaurant
MAX_TABLES = {"regular": 2, "event": 10}   # tables one booking can take
INCLUDED_CHAIRS = 4                        # chairs that come with each table
MAX_CHAIRS_PER_TABLE = 6                   # so up to 2 additional chairs per table
EVENT_MAX_GUESTS = 60                      # pax limit for a whole-restaurant event
EVENT_MIN_DAYS_AHEAD = 7                   # events must be booked a week ahead

# Start times and lengths go in steps of SLOT_MINUTES, and guests may stay up to
# one extra slot (overtime, paid at the restaurant). That extra slot is kept free
# when checking for clashes.
SLOT_MINUTES = {"regular": 30, "event": 60}
MAX_HOURS = {"regular": 2, "event": 6}

TABLE_FEE = 200                # per table
TABLE_HOURLY_RATE = 100        # per table per hour (prorated by the half hour)
EXTRA_CHAIR_FEE = 50           # per additional chair
DOWNPAYMENT_RATE = 0.5         # paid by GCash when booking; the rest at the restaurant

RESERVATION_TYPES = ("regular", "event")
OCCASIONS = ("Birthday", "Meeting", "Anniversary")
STATES = ("ACTIVE", "COMPLETED", "CANCELLED")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CONTACT_RE = re.compile(r"^09\d{9}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BookingError(Exception):
    """Raised when a reservation request breaks a rule.

    ``errors`` maps a field name (or "booking") to a human-readable message.
    """

    def __init__(self, errors):
        super().__init__("; ".join(errors.values()))
        self.errors = errors


# ------------------------------------------------------------------ helpers

def now_manila():
    return datetime.now(MANILA)


def parse_hhmm(value):
    """'13:30' -> 810 (minutes since midnight), or None if invalid."""
    if not isinstance(value, str):
        return None
    match = _TIME_RE.match(value.strip())
    if not match:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


def to_offset(minute_of_day):
    """Minutes since midnight -> minutes since 10:00 AM opening (0-1439)."""
    return (minute_of_day - OPEN_MINUTE) % 1440


def offset_to_hhmm(offset):
    """Minutes since opening -> 'HH:MM' wall-clock time."""
    minute_of_day = (OPEN_MINUTE + offset) % 1440
    return f"{minute_of_day // 60:02d}:{minute_of_day % 60:02d}"


def overtime_minutes(reservation_type):
    """How long guests may stay past the booked time (for a fee)."""
    return SLOT_MINUTES[reservation_type]


def overtime_fee(reservation_type, tables):
    """Fee for using the whole overtime allowance: the hourly table rate for that time."""
    return float(TABLE_HOURLY_RATE * tables * overtime_minutes(reservation_type) / 60)


def _hours_text(hours):
    return f"{hours:g} hr"


def compute_price(tables, hours, extra_chairs=0):
    """Return (total, breakdown): tables + time per table + additional chairs."""
    breakdown = [
        {"label": "Tables", "detail": f"{tables} x Php {TABLE_FEE}", "amount": float(TABLE_FEE * tables)},
        {"label": "Time", "detail": f"{tables} table(s) x {_hours_text(hours)} x Php {TABLE_HOURLY_RATE}",
         "amount": float(TABLE_HOURLY_RATE * tables * hours)},
    ]
    if extra_chairs:
        breakdown.append({"label": "Additional chairs", "detail": f"{extra_chairs} x Php {EXTRA_CHAIR_FEE}",
                          "amount": float(EXTRA_CHAIR_FEE * extra_chairs)})
    return float(sum(item["amount"] for item in breakdown)), breakdown


def split_payment(total):
    """Return (downpayment, balance): half now by GCash, the rest on arrival."""
    centavos = round(float(total) * 100)
    down = math.ceil(centavos * DOWNPAYMENT_RATE)  # odd centavo goes to the downpayment
    return down / 100, (centavos - down) / 100


def balance_after(total, amount_paid):
    """What is still due at the restaurant after the admin recorded the GCash payment."""
    return max(0, round(float(total) * 100) - round(float(amount_paid or 0) * 100)) / 100


def _as_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


# --------------------------------------------------------------- validation

def validate_reservation(payload, now=None):
    """Validate a reservation request and return a normalized dict.

    Raises BookingError with per-field messages when anything is invalid.
    """
    if not isinstance(payload, dict):
        raise BookingError({"body": "Request body must be a JSON object."})

    now = now or now_manila()
    errors = {}

    rtype = payload.get("reservation_type", "regular")
    if rtype not in RESERVATION_TYPES:
        errors["reservation_type"] = "reservation_type must be 'regular' or 'event'."

    name = payload.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not 2 <= len(name) <= 100:
        errors["name"] = "Name must be 2 to 100 characters."

    email = payload.get("email")
    email = email.strip() if isinstance(email, str) else ""
    if len(email) > 254 or not _EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."

    contact = payload.get("contact_number")
    contact = contact.strip() if isinstance(contact, str) else ""
    if not _CONTACT_RE.match(contact):
        errors["contact_number"] = "Contact number must be 11 digits starting with 09."

    kind = "Event" if rtype == "event" else "Table"
    max_tables = MAX_TABLES.get(rtype, TOTAL_TABLES)
    tables = _as_int(payload.get("tables", 1))
    if tables is None or not 1 <= tables <= max_tables:
        errors["tables"] = f"{kind} reservations can have 1 to {max_tables} table(s)."
        tables = None

    extra_chairs = _as_int(payload.get("extra_chairs", 0) or 0)
    max_extra = (MAX_CHAIRS_PER_TABLE - INCLUDED_CHAIRS) * (tables or max_tables)
    if extra_chairs is None or not 0 <= extra_chairs <= max_extra:
        errors["extra_chairs"] = (f"You can add up to {MAX_CHAIRS_PER_TABLE - INCLUDED_CHAIRS} chairs per table "
                                  f"({MAX_CHAIRS_PER_TABLE} chairs max).")
        extra_chairs = None

    guests = _as_int(payload.get("number_of_guests"))
    if guests is None or guests < 1:
        errors["number_of_guests"] = "Guests must be a whole number, at least 1."
    elif rtype == "event" and guests > EVENT_MAX_GUESTS:
        errors["number_of_guests"] = f"Events are limited to {EVENT_MAX_GUESTS} guests."
    elif tables is not None and extra_chairs is not None:
        # Guests beyond the included chairs get additional chairs automatically.
        extra_chairs = max(extra_chairs, guests - tables * INCLUDED_CHAIRS)
        if guests > tables * MAX_CHAIRS_PER_TABLE:
            errors["number_of_guests"] = (
                f"{tables} table(s) seat at most {tables * MAX_CHAIRS_PER_TABLE} guests "
                f"({MAX_CHAIRS_PER_TABLE} chairs per table). Please add tables.")

    occasion = payload.get("occasion") or None
    if occasion is not None and occasion not in OCCASIONS:
        errors["occasion"] = "Occasion must be Birthday, Meeting, Anniversary, or empty."

    res_date = None
    raw_date = payload.get("date")
    if isinstance(raw_date, str) and _DATE_RE.match(raw_date.strip()):
        try:
            res_date = date.fromisoformat(raw_date.strip())
        except ValueError:
            pass
    if res_date is None:
        errors["date"] = "Date must be a valid date (YYYY-MM-DD)."

    start_minute = parse_hhmm(payload.get("start_time"))
    if start_minute is None:
        errors["start_time"] = "Start time must be in HH:MM (24-hour) format."

    step = SLOT_MINUTES.get(rtype, 30)
    longest = MAX_HOURS.get(rtype, max(MAX_HOURS.values()))
    hours = _as_number(payload.get("hours"))
    if (hours is None or not step / 60 <= hours <= longest
            or abs(hours * 60 / step - round(hours * 60 / step)) > 1e-9):
        steps = "30 minutes" if step == 30 else "1 hour"
        errors["hours"] = f"{kind} reservations can be {step / 60:g} to {longest} hours, in steps of {steps}."

    if errors:
        raise BookingError(errors)

    # ---- cross-field rules (only once every field parsed) ----
    start_offset = to_offset(start_minute)
    if start_offset >= CLOSE_OFFSET:
        raise BookingError({"start_time": "We're open 10:00 AM to 11:00 PM. Please pick a start time in those hours."})
    if start_minute % step:
        when = "on the hour or half hour (e.g. 6:00 or 6:30)" if step == 30 else "on the hour (e.g. 6:00 PM)"
        raise BookingError({"start_time": f"{kind} reservations start {when}."})

    end_offset = start_offset + int(round(hours * 60))
    if end_offset > CLOSE_OFFSET:
        raise BookingError({"hours": "Reservation must end by 11:00 PM (closing time)."})

    start_at = datetime.combine(res_date, time(start_minute // 60, start_minute % 60), MANILA)
    if start_at <= now:
        raise BookingError({"date": "Reservation date and start time cannot be in the past."})
    if res_date > now.astimezone(MANILA).date() + timedelta(days=MAX_DAYS_AHEAD):
        raise BookingError({"date": f"Reservations can be made up to {MAX_DAYS_AHEAD} days ahead."})
    if rtype == "event" and res_date < now.astimezone(MANILA).date() + timedelta(days=EVENT_MIN_DAYS_AHEAD):
        raise BookingError({"date": f"Events must be booked at least {EVENT_MIN_DAYS_AHEAD} days (1 week) in advance."})

    price, breakdown = compute_price(tables, hours, extra_chairs)

    return {
        "reservation_type": rtype,
        "name": name,
        "email": email,
        "contact_number": contact,
        "number_of_guests": guests,
        "occasion": occasion,
        "date": res_date.isoformat(),
        "start_time": offset_to_hhmm(start_offset),
        "end_time": offset_to_hhmm(end_offset),
        "hours": float(hours),
        "start_offset": start_offset,
        "end_offset": end_offset,
        "tables": tables,
        "extra_chairs": extra_chairs,
        "estimated_price": price,
        "breakdown": breakdown,
        "overtime_minutes": overtime_minutes(rtype),
        "overtime_fee": overtime_fee(rtype, tables),
    }


def find_conflict(new, overlapping):
    """Return an error message if ``new`` clashes with existing bookings.

    ``overlapping`` holds ACTIVE reservations on the same date whose time
    (including their overtime allowance) overlaps ``new`` (each with
    reservation_type and tables).
    """
    if not overlapping:
        return None
    if new["reservation_type"] == "event":
        return "This time slot is already booked. Events need the whole restaurant."
    if any(r["reservation_type"] == "event" for r in overlapping):
        return "This time slot is reserved for a private event."
    booked = sum(int(r.get("tables") or 1) for r in overlapping)
    if booked + new["tables"] > TOTAL_TABLES:
        left = max(TOTAL_TABLES - booked, 0)
        return (f"Only {left} table(s) left at that time. "
                "Please choose another time or fewer tables.")
    return None
