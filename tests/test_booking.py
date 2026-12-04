from datetime import datetime, timedelta

import pytest

from cafe import booking
from cafe.booking import MANILA, BookingError, compute_price, find_conflict, validate_reservation

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=MANILA)    # 8 AM, before opening
TOMORROW = (NOW.date() + timedelta(days=1)).isoformat()
NEXT_WEEK = (NOW.date() + timedelta(days=8)).isoformat()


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
        "tables": 1,
        "extra_chairs": 0,
    }
    base.update(overrides)
    return base


def event_payload(**overrides):
    base = {"reservation_type": "event", "date": NEXT_WEEK, "start_time": "17:00", "hours": 2,
            "tables": 5, "number_of_guests": 20}
    base.update(overrides)
    return payload(**base)


# ---------------- pricing ----------------

def test_price_is_tables_plus_time_plus_chairs():
    total, breakdown = compute_price(2, 1.5, 3)
    assert total == 2 * 200 + 2 * 1.5 * 100 + 3 * 50 == 850
    assert [b["label"] for b in breakdown] == ["Tables", "Time", "Additional chairs"]


def test_no_chair_line_without_additional_chairs():
    total, breakdown = compute_price(1, 0.5)
    assert total == 200 + 50 and len(breakdown) == 2


def test_validated_booking_carries_price_and_overtime():
    data = validate_reservation(payload(tables=2, extra_chairs=2, number_of_guests=10, hours=1.5), now=NOW)
    assert data["estimated_price"] == 800
    assert data["overtime_minutes"] == 30 and data["overtime_fee"] == 100
    event = validate_reservation(event_payload(tables=10, extra_chairs=10, number_of_guests=50, hours=3), now=NOW)
    assert event["overtime_minutes"] == 60 and event["overtime_fee"] == 1000


def test_projector_and_mic_are_ignored():
    data = validate_reservation(payload(projector=True, mic=True), now=NOW)
    assert "projector" not in data and "mic" not in data


# ---------------- tables, chairs, guests ----------------

def test_regular_takes_one_or_two_tables():
    assert validate_reservation(payload(tables=2, number_of_guests=8), now=NOW)
    for bad in (0, 3, "x"):
        with pytest.raises(BookingError) as exc:
            validate_reservation(payload(tables=bad), now=NOW)
        assert "tables" in exc.value.errors


def test_event_takes_up_to_ten_tables_and_sixty_guests():
    assert validate_reservation(event_payload(tables=10, extra_chairs=20, number_of_guests=60), now=NOW)
    with pytest.raises(BookingError) as exc:
        validate_reservation(event_payload(tables=11), now=NOW)
    assert "tables" in exc.value.errors
    with pytest.raises(BookingError) as exc:
        validate_reservation(event_payload(tables=10, extra_chairs=20, number_of_guests=61), now=NOW)
    assert "number_of_guests" in exc.value.errors


def test_up_to_two_additional_chairs_per_table():
    assert validate_reservation(payload(tables=2, extra_chairs=4, number_of_guests=12), now=NOW)
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(tables=2, extra_chairs=5), now=NOW)
    assert "extra_chairs" in exc.value.errors


def test_extra_guests_get_additional_chairs_automatically():
    data = validate_reservation(event_payload(tables=10, extra_chairs=0, number_of_guests=60), now=NOW)
    assert data["extra_chairs"] == 20                                # 60 guests - 40 included chairs
    assert data["estimated_price"] == 10 * 200 + 10 * 2 * 100 + 20 * 50
    assert validate_reservation(payload(tables=1, number_of_guests=5), now=NOW)["extra_chairs"] == 1
    # asking for more chairs than needed is fine; fewer is topped up
    assert validate_reservation(payload(tables=2, extra_chairs=3, number_of_guests=4), now=NOW)["extra_chairs"] == 3


def test_guests_cannot_exceed_six_per_table():
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(tables=1, number_of_guests=7), now=NOW)
    assert "number_of_guests" in exc.value.errors and "add tables" in exc.value.errors["number_of_guests"]


# ---------------- times ----------------

def test_opening_and_closing_times():
    first = validate_reservation(payload(start_time="10:00", hours=1), now=NOW)
    assert first["start_offset"] == 0 and first["end_time"] == "11:00"
    last = validate_reservation(payload(start_time="21:00", hours=2), now=NOW)
    assert last["end_time"] == "23:00" and last["end_offset"] == 780


def test_cannot_end_after_11pm():
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(start_time="22:00", hours=1.5), now=NOW)
    assert "hours" in exc.value.errors


@pytest.mark.parametrize("start", ["09:30", "23:00", "23:30", "00:00", "06:00"])
def test_cannot_start_outside_opening_hours(start):
    with pytest.raises(BookingError) as exc:
        validate_reservation(payload(start_time=start, hours=0.5), now=NOW)
    assert "start_time" in exc.value.errors


def test_regular_starts_every_30_minutes_events_every_hour():
    assert validate_reservation(payload(start_time="18:30"), now=NOW)
    for bad in ("18:15", "18:45", "18:01"):
        with pytest.raises(BookingError) as exc:
            validate_reservation(payload(start_time=bad), now=NOW)
        assert "start_time" in exc.value.errors
    assert validate_reservation(event_payload(start_time="18:00"), now=NOW)
    with pytest.raises(BookingError) as exc:
        validate_reservation(event_payload(start_time="18:30"), now=NOW)
    assert "start_time" in exc.value.errors


def test_length_steps_and_limits_depend_on_type():
    for ok in (0.5, 1, 1.5, 2):
        assert validate_reservation(payload(hours=ok), now=NOW)
    for bad in (0.25, 0.75, 2.5, 3):
        with pytest.raises(BookingError) as exc:
            validate_reservation(payload(hours=bad), now=NOW)
        assert "hours" in exc.value.errors
    assert validate_reservation(event_payload(start_time="12:00", hours=6), now=NOW)
    for bad in (0.5, 1.5, 7):
        with pytest.raises(BookingError) as exc:
            validate_reservation(event_payload(start_time="12:00", hours=bad), now=NOW)
        assert "hours" in exc.value.errors


def test_events_need_a_week_ahead():
    soon = (NOW.date() + timedelta(days=6)).isoformat()
    with pytest.raises(BookingError) as exc:
        validate_reservation(event_payload(date=soon), now=NOW)
    assert "date" in exc.value.errors and "week" in exc.value.errors["date"]
    assert validate_reservation(event_payload(date=(NOW.date() + timedelta(days=7)).isoformat()), now=NOW)
    # regular bookings can still be made for tomorrow
    assert validate_reservation(payload(date=TOMORROW), now=NOW)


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
    ("number_of_guests", 7),
    ("number_of_guests", True),
    ("tables", True),
    ("extra_chairs", -1),
    ("date", "2026-02-30"),
    ("start_time", "3pm"),
    ("hours", 0),
    ("hours", 1.25),
    ("hours", 2.5),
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
    assert find_conflict({"reservation_type": "regular", "tables": 2}, []) is None


def test_event_blocks_everything():
    existing = [{"reservation_type": "event", "tables": 5}]
    assert find_conflict({"reservation_type": "regular", "tables": 1}, existing)


def test_event_needs_empty_slot():
    existing = [{"reservation_type": "regular", "tables": 1}]
    assert find_conflict({"reservation_type": "event", "tables": 10}, existing)


def test_regular_capacity_is_10_tables():
    existing = [{"reservation_type": "regular", "tables": 2}] * 4      # 8 tables taken
    assert find_conflict({"reservation_type": "regular", "tables": 2}, existing) is None
    existing = existing + [{"reservation_type": "regular", "tables": 1}]  # 9 taken
    assert "1 table(s) left" in find_conflict({"reservation_type": "regular", "tables": 2}, existing)
