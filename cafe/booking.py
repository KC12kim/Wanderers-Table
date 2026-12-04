"""Reservation business rules for The Wanderer's Table.

Pure functions only (no Flask, no database) so the rules are easy to test.

Times are handled as "offsets": minutes since the restaurant opens at 1:00 PM.
The restaurant is open 1:00 PM - 1:00 AM, so valid offsets run from 0 (1:00 PM)
to 720 (1:00 AM). Using offsets keeps overlap checks correct across midnight.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone

MANILA = timezone(timedelta(hours=8), "Asia/Manila")

OPEN_MINUTE = 13 * 60          # 1:00 PM as minutes since midnight
CLOSE_OFFSET = 12 * 60         # 1:00 AM is 720 minutes after opening
MAX_GUESTS = 20                # per booking, and per hour for regular bookings
MAX_HOURS = 12
MAX_DAYS_AHEAD = 180

REGULAR_FLAT_RATE = 75         # per guest, stays under 2 hours
REGULAR_HOURLY_RATE = 50       # per guest per hour, 2 hours or more
EVENT_HOURLY_RATE = 1000       # whole-space event, per hour
EQUIPMENT_HOURLY_RATE = 150    # projector / speaker with mic, per hour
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
    """Minutes since midnight -> minutes since 1:00 PM opening (0-1439)."""
    return (minute_of_day - OPEN_MINUTE) % 1440


def offset_to_hhmm(offset):
    """Minutes since opening -> 'HH:MM' wall-clock time."""
    minute_of_day = (OPEN_MINUTE + offset) % 1440
    return f"{minute_of_day // 60:02d}:{minute_of_day % 60:02d}"


def booked_hours(reservation_type, hours):
    """Hours actually reserved and billed.

    Events, and regular stays of 2+ hours, are rounded up to whole hours.
    Regular stays under 2 hours keep their length and pay the flat rate.
    """
    if reservation_type == "event" or hours >= 2:
        return float(math.ceil(hours))
    return float(hours)


def compute_price(reservation_type, hours, guests, projector=False, mic=False):
    """Return (total, breakdown). ``hours`` is the requested duration."""
    billed = booked_hours(reservation_type, hours)
    breakdown = []

    if reservation_type == "regular":
        if hours < 2:
            total = REGULAR_FLAT_RATE * guests
            breakdown.append({
                "label": "Flat rate (under 2 hrs)",
                "detail": f"{guests} guest(s) x Php {REGULAR_FLAT_RATE}",
                "amount": total,
            })
        else:
            total = REGULAR_HOURLY_RATE * billed * guests
            breakdown.append({
                "label": "Hourly rate",
                "detail": f"{int(billed)} hr x {guests} guest(s) x Php {REGULAR_HOURLY_RATE}",
                "amount": total,
            })
        return float(total), breakdown

    total = EVENT_HOURLY_RATE * billed
    breakdown.append({
        "label": "Event space",
        "detail": f"{int(billed)} hr x Php {EVENT_HOURLY_RATE}",
        "amount": total,
    })
    for enabled, label in ((projector, "Projector"), (mic, "Speaker with microphone")):
        if enabled:
            amount = EQUIPMENT_HOURLY_RATE * billed
            breakdown.append({
                "label": label,
                "detail": f"{int(billed)} hr x Php {EQUIPMENT_HOURLY_RATE}",
                "amount": amount,
            })
            total += amount
    return float(total), breakdown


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


def _as_flag(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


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

    guests = _as_int(payload.get("number_of_guests"))
    if guests is None or not 1 <= guests <= MAX_GUESTS:
        errors["number_of_guests"] = f"Guests must be a whole number from 1 to {MAX_GUESTS}."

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

    hours = _as_number(payload.get("hours"))
    if hours is None or not 0.5 <= hours <= MAX_HOURS or (hours * 2) != int(hours * 2):
        errors["hours"] = f"Hours must be between 0.5 and {MAX_HOURS}, in steps of 0.5."

    if errors:
        raise BookingError(errors)

    # ---- cross-field rules (only once every field parsed) ----
    start_offset = to_offset(start_minute)
    if start_offset >= CLOSE_OFFSET:
        raise BookingError({"start_time": "Reservations must start between 1:00 PM and 12:59 AM."})

    billed = booked_hours(rtype, hours)
    end_offset = start_offset + int(round(billed * 60))
    if end_offset > CLOSE_OFFSET:
        raise BookingError({"hours": "Reservation must end by 1:00 AM (closing time)."})

    # Starts after midnight belong to the night of the chosen date.
    start_day = res_date + timedelta(days=1) if start_minute < OPEN_MINUTE else res_date
    start_at = datetime.combine(start_day, time(start_minute // 60, start_minute % 60), MANILA)
    if start_at <= now:
        raise BookingError({"date": "Reservation date and start time cannot be in the past."})
    if res_date > now.astimezone(MANILA).date() + timedelta(days=MAX_DAYS_AHEAD):
        raise BookingError({"date": f"Reservations can be made up to {MAX_DAYS_AHEAD} days ahead."})

    projector = rtype == "event" and _as_flag(payload.get("projector", False))
    mic = rtype == "event" and _as_flag(payload.get("mic", False))
    price, breakdown = compute_price(rtype, hours, guests, projector, mic)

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
        "requested_hours": hours,
        "hours": billed,
        "start_offset": start_offset,
        "end_offset": end_offset,
        "projector": projector,
        "mic": mic,
        "estimated_price": price,
        "breakdown": breakdown,
    }


def find_conflict(new, overlapping):
    """Return an error message if ``new`` clashes with existing bookings.

    ``overlapping`` holds ACTIVE reservations on the same date whose time
    range overlaps ``new`` (each with reservation_type and number_of_guests).
    """
    if not overlapping:
        return None
    if new["reservation_type"] == "event":
        return "This time slot is already booked. Events need the whole restaurant."
    if any(r["reservation_type"] == "event" for r in overlapping):
        return "This time slot is reserved for a private event."
    booked = sum(int(r["number_of_guests"]) for r in overlapping)
    if booked + new["number_of_guests"] > MAX_GUESTS:
        left = max(MAX_GUESTS - booked, 0)
        return (f"Only {left} seat(s) left for that time. "
                f"Regular bookings are limited to {MAX_GUESTS} guests at a time.")
    return None
