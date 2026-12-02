from datetime import datetime, timedelta

import pytest

from cafe import booking
from cafe.booking import MANILA, BookingError, compute_price, find_conflict, validate_reservation

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=MANILA)   # noon, before opening
TOMORROW = (NOW.date() + timedelta(days=1)).isoformat()


def payload(**overrides):
    base = {
        "reservation_type": "regular",
        "name": "Juan Dela Cruz",
        "email": "juan@example.com",
        "contact_number": "09171234567",
        "number_of_guests": 2,
        "occasion": None,
        "date": TOMORROW,
        "start_time": "15:00",
        "hours": 1,
    }
    base.update(overrides)
    return base


# ---------------- pricing ----------------

def test_regular_under_two_hours_is_flat_rate_per_guest():
    assert compute_price("regular", 1.5, 3)[0] == 75 * 3


def test_regular_two_hours_or_more_rounds_up_and_charges_hourly():
    assert compute_price("regular", 2.5, 2)[0] == 50 * 3 * 2


def test_event_rounds_up_and_adds_equipment():
    total, breakdown = compute_price("event", 2.5, 10, projector=True, mic=True)
    assert total == (1000 + 150 + 150) * 3
    assert [b["label"] for b in breakdown] == ["Event space", "Projector", "Speaker with microphone"]


def test_regular_ignores_equipment():
    data = validate_reservation(payload(projector=True, mic=True), now=NOW)
    assert data["projector"] is False and data["mic"] is False


# ---------------- times ----------------

def test_end_time_across_midnight():
    data = validate_reservation(payload(start_time="23:30", hours=1.5), now=NOW)
    assert data["end_time"] == "01:00"
    assert data["end_offset"] == 720


def test_cannot_end_after_1am():
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(start_time="23:30", hours=2), now=NOW)
    assert "hours" in exc.value.errors


@pytest.mark.parametrize("start", ["12:59", "01:00", "09:00"])
def test_cannot_start_outside_opening_hours(start):
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(start_time=start), now=NOW)
    assert "start_time" in exc.value.errors


def test_after_midnight_start_is_allowed():
    data = validate_reservation(payload(start_time="00:15", hours=0.5), now=NOW)
    assert data["start_offset"] == 11 * 60 + 15


def test_past_date_rejected():
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(date="2026-12-01"), now=NOW)
    assert "date" in exc.value.errors


def test_today_earlier_time_rejected_but_later_time_ok():
    today = NOW.date().isoformat()
    later_now = NOW.replace(hour=16)
    with pytest.raises(BookingError):
        validate_reservation(payload(date=today, start_time="15:00"), now=later_now)
    assert validate_reservation(payload(date=today, start_time="17:00"), now=later_now)


def test_tonight_after_midnight_still_bookable_at_11pm():
    # It's 11 PM on Dec 2; a 12:30 AM start "on Dec 2" is the same night.
    late = NOW.replace(hour=23)
    assert validate_reservation(payload(date=NOW.date().isoformat(), start_time="00:30", hours=0.5), now=late)


def test_too_far_ahead_rejected():
    far = (NOW.date() + timedelta(days=booking.MAX_DAYS_AHEAD + 1)).isoformat()
    with pytest.raises(BookingError):
        validate_reservation(payload(date=far), now=NOW)


# ---------------- field validation ----------------

@pytest.mark.parametrize("field,value", [
    ("name", "J"),
    ("email", "not-an-email"),
    ("contact_number", "0917123456"),
    ("contact_number", "08171234567"),
    ("number_of_guests", 0),
    ("number_of_guests", 21),
    ("number_of_guests", True),
    ("date", "2026-02-30"),
    ("start_time", "3pm"),
    ("hours", 0),
    ("hours", 1.25),
    ("hours", 13),
    ("reservation_type", "vip"),
    ("occasion", "Wedding"),
])
def test_invalid_fields(field, value):
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(**{field: value}), now=NOW)
    assert field in exc.value.errors


def test_non_dict_body_rejected():
    with pytest.raises(BookingError):
        validate_reservation(["not", "a", "dict"], now=NOW)


# ---------------- conflicts ----------------

def test_no_conflict_when_nothing_overlaps():
    assert find_conflict({"reservation_type": "regular", "number_of_guests": 5}, []) is None


def test_event_blocks_everything():
    existing = [{"reservation_type": "event", "number_of_guests": 5}]
    assert find_conflict({"reservation_type": "regular", "number_of_guests": 1}, existing)


def test_event_needs_empty_slot():
    existing = [{"reservation_type": "regular", "number_of_guests": 1}]
    assert find_conflict({"reservation_type": "event", "number_of_guests": 1}, existing)


def test_regular_capacity_is_20_guests():
    existing = [{"reservation_type": "regular", "number_of_guests": 10},
                {"reservation_type": "regular", "number_of_guests": 8}]
    assert find_conflict({"reservation_type": "regular", "number_of_guests": 2}, existing) is None
    assert find_conflict({"reservation_type": "regular", "number_of_guests": 3}, existing)
