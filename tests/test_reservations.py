import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.database.connection import SessionLocal
from app.errors import NoAvailabilityError, PaymentInitiationError, ValidationFailed
from app.payments.service import payment_service
from app.reservations.pricing import calculate_quote
from app.reservations.repository import ReservationRepository
from app.reservations.schemas import ReservationCreate
from app.reservations.service import reservation_service
from tests.conftest import callback_payload


def booking(hostel, room_type, stay, phone="254708374149"):
    return ReservationCreate(
        hostel_id=hostel.id, room_type_id=room_type.id,
        check_in=stay[0], check_out=stay[1],
        customer_name="Muhammad", customer_phone=phone,
    )


async def reserve(hostel, room_type, stay):
    async with SessionLocal() as db:
        return await reservation_service.create_reservation(db, booking(hostel, room_type, stay))


async def reservation_status(reservation_id):
    async with SessionLocal() as db:
        return (await reservation_service.get_reservation(db, reservation_id)).status


async def send_callback(payload):
    async with SessionLocal() as db:
        return await payment_service.process_callback(payload, db)


async def row(sql, **params):
    async with SessionLocal() as db:
        return (await db.execute(text(sql), params)).first()


# ---------------------------------------------------------------- pricing
def test_price_is_nights_times_rate():
    ci = date(2027, 1, 10)
    assert calculate_quote(Decimal("1500"), ci, date(2027, 1, 13)) == Decimal("4500")


def test_price_rounds_up_to_whole_shilling():
    ci = date(2027, 1, 10)
    assert calculate_quote(Decimal("999.50"), ci, date(2027, 1, 12)) == Decimal("1999")  # 1999.00
    assert calculate_quote(Decimal("100.25"), ci, date(2027, 1, 12)) == Decimal("201")   # 200.50 -> 201


@pytest.mark.parametrize("ci,co", [
    (date(2027, 1, 10), date(2027, 1, 10)),   # zero nights
    (date(2027, 1, 10), date(2027, 1, 9)),    # backwards
    (date(2027, 1, 1), date(2027, 6, 1)),     # absurdly long
])
def test_invalid_dates_rejected(ci, co):
    with pytest.raises(ValidationFailed):
        calculate_quote(Decimal("1000"), ci, co)


async def test_server_prices_the_stay_and_charges_that_amount(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(price="1500.00")
    reservation, _ = await reserve(hostel, rt, stay)
    assert reservation.quoted_amount == Decimal("4500.00")      # 3 nights x 1500
    assert fake_daraja["calls"][0]["amount"] == 4500            # STK push used the server price


# ----------------------------------------------------------- availability
async def test_availability_counts_free_rooms(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=2)
    async with SessionLocal() as db:
        before = await reservation_service.check_availability(db, hostel.id, *stay)
    assert before[0]["rooms_available"] == 2
    await reserve(hostel, rt, stay)
    async with SessionLocal() as db:
        after = await reservation_service.check_availability(db, hostel.id, *stay)
    assert after[0]["rooms_available"] == 1


async def test_overlapping_dates_are_blocked(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=1)
    await reserve(hostel, rt, stay)
    overlap = (stay[0] + timedelta(days=1), stay[1] + timedelta(days=2))
    with pytest.raises(NoAvailabilityError):
        await reserve(hostel, rt, overlap)


async def test_back_to_back_stays_are_allowed(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=1)
    await reserve(hostel, rt, stay)
    next_stay = (stay[1], stay[1] + timedelta(days=2))   # check-in on the previous check-out day
    reservation, _ = await reserve(hostel, rt, next_stay)
    assert reservation.status == "PENDING"


async def test_past_check_in_rejected(make_inventory, fake_daraja):
    hostel, rt = await make_inventory()
    yesterday = date.today() - timedelta(days=1)
    with pytest.raises(ValidationFailed):
        await reserve(hostel, rt, (yesterday, yesterday + timedelta(days=2)))


# ---------------------------------------------------- concurrency (the big one)
async def test_two_simultaneous_requests_for_one_room_only_one_wins(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=1)
    results = await asyncio.gather(
        reserve(hostel, rt, stay), reserve(hostel, rt, stay), return_exceptions=True
    )
    wins = [r for r in results if not isinstance(r, Exception)]
    losses = [r for r in results if isinstance(r, NoAvailabilityError)]
    assert len(wins) == 1 and len(losses) == 1
    count = await row("SELECT count(*) FROM reservations WHERE status IN ('PENDING','CONFIRMED')")
    assert count[0] == 1


async def test_many_simultaneous_requests_never_oversell(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=2)
    results = await asyncio.gather(*[reserve(hostel, rt, stay) for _ in range(6)], return_exceptions=True)
    wins = [r for r in results if not isinstance(r, Exception)]
    assert len(wins) == 2                       # exactly as many as there are rooms
    assert len({w[0].room_id for w in wins}) == 2   # and each got a different room


async def test_database_itself_refuses_double_booking(make_inventory, stay, fake_daraja):
    """Even a buggy app/raw SQL can't double-book: the EXCLUDE constraint is the real guard."""
    hostel, rt = await make_inventory(rooms=1)
    reservation, _ = await reserve(hostel, rt, stay)
    from sqlalchemy.exc import IntegrityError
    async with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            await db.execute(text(
                "INSERT INTO reservations (hostel_id, room_id, customer_name, customer_phone,"
                " check_in, check_out, quoted_amount, currency)"
                " VALUES (:h, :r, 'x', '254700000000', :ci, :co, 1, 'KES')"),
                {"h": hostel.id, "r": reservation.room_id, "ci": stay[0], "co": stay[1]})
            await db.flush()


# ------------------------------------------------------------------ payments
async def test_pending_reservation_is_linked_to_payment(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    assert reservation.status == "PENDING"
    p = await row("SELECT reservation_id, status, amount FROM payments WHERE checkout_request_id=:c",
                  c=checkout_id)
    assert p.reservation_id == reservation.id and p.status == "PENDING" and p.amount == Decimal("4500.00")


async def test_successful_payment_confirms_reservation(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    result = await send_callback(callback_payload(checkout_id, 0, amount=4500))
    assert result["status"] == "SUCCESS"
    assert await reservation_status(reservation.id) == "CONFIRMED"
    p = await row("SELECT status, mpesa_receipt_number FROM payments WHERE checkout_request_id=:c", c=checkout_id)
    assert p.status == "SUCCESS" and p.mpesa_receipt_number == "TEST123ABC"


async def test_failed_payment_fails_reservation_and_frees_room(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=1)
    reservation, checkout_id = await reserve(hostel, rt, stay)
    result = await send_callback(callback_payload(checkout_id, 1032))   # user cancelled
    assert result["status"] == "FAILED"
    assert await reservation_status(reservation.id) == "FAILED"
    p = await row("SELECT status FROM payments WHERE checkout_request_id=:c", c=checkout_id)
    assert p.status == "FAILED"
    again, _ = await reserve(hostel, rt, stay)          # room is bookable again
    assert again.status == "PENDING"


async def test_wrong_amount_does_not_confirm(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    await send_callback(callback_payload(checkout_id, 0, amount=10))
    assert await reservation_status(reservation.id) == "FAILED"
    p = await row("SELECT result_description FROM payments WHERE checkout_request_id=:c", c=checkout_id)
    assert "AMOUNT_MISMATCH" in p.result_description


async def test_stk_rejection_fails_reservation_immediately(make_inventory, stay, fake_daraja):
    fake_daraja["accept"] = False
    hostel, rt = await make_inventory(rooms=1)
    with pytest.raises(PaymentInitiationError):
        await reserve(hostel, rt, stay)
    r = await row("SELECT status FROM reservations")
    assert r.status == "FAILED"
    fake_daraja["accept"] = True
    again, _ = await reserve(hostel, rt, stay)          # dates were released
    assert again.status == "PENDING"


# --------------------------------------------------------- duplicate callbacks
async def test_duplicate_success_callback_is_ignored(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    payload = callback_payload(checkout_id, 0, amount=4500)
    first = await send_callback(payload)
    second = await send_callback(payload)
    assert first["status"] == "SUCCESS" and second["status"] == "DUPLICATE"
    assert await reservation_status(reservation.id) == "CONFIRMED"


async def test_late_failure_callback_cannot_undo_a_confirmed_booking(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    await send_callback(callback_payload(checkout_id, 0, amount=4500))
    await send_callback(callback_payload(checkout_id, 1032))
    assert await reservation_status(reservation.id) == "CONFIRMED"


async def test_simultaneous_duplicate_callbacks_apply_once(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    payload = callback_payload(checkout_id, 0, amount=4500)
    results = await asyncio.gather(send_callback(payload), send_callback(payload))
    assert sorted(r["status"] for r in results) == ["DUPLICATE", "SUCCESS"]
    assert await reservation_status(reservation.id) == "CONFIRMED"


async def test_callback_for_unknown_payment_is_harmless(fake_daraja):
    result = await send_callback(callback_payload("ws_CO_does_not_exist", 0, amount=1))
    assert result["status"] == "UNKNOWN_PAYMENT"


# ----------------------------------------------------------------- expiration
async def force_expiry(reservation_id):
    async with SessionLocal() as db:
        await db.execute(text("UPDATE reservations SET expires_at = :t WHERE id = :i"),
                         {"t": datetime.now(timezone.utc) - timedelta(minutes=1), "i": reservation_id})
        await db.commit()


async def test_unpaid_reservation_expires_and_frees_room(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=1)
    reservation, _ = await reserve(hostel, rt, stay)
    await force_expiry(reservation.id)
    async with SessionLocal() as db:
        assert await reservation_service.expire_stale(db) == 1
    assert await reservation_status(reservation.id) == "EXPIRED"
    again, _ = await reserve(hostel, rt, stay)
    assert again.status == "PENDING"


async def test_new_booking_does_not_wait_for_the_sweeper(make_inventory, stay, fake_daraja):
    """A timed-out hold is cleared on demand when someone else tries to book that room."""
    hostel, rt = await make_inventory(rooms=1)
    stale, _ = await reserve(hostel, rt, stay)
    await force_expiry(stale.id)
    fresh, _ = await reserve(hostel, rt, stay)           # no sweeper ran in between
    assert fresh.status == "PENDING"
    assert await reservation_status(stale.id) == "EXPIRED"


async def test_confirmed_reservations_never_expire(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory()
    reservation, checkout_id = await reserve(hostel, rt, stay)
    await send_callback(callback_payload(checkout_id, 0, amount=4500))
    await force_expiry(reservation.id)
    async with SessionLocal() as db:
        assert await reservation_service.expire_stale(db) == 0
    assert await reservation_status(reservation.id) == "CONFIRMED"


async def test_payment_after_expiry_is_flagged_not_confirmed(make_inventory, stay, fake_daraja):
    hostel, rt = await make_inventory(rooms=1)
    reservation, checkout_id = await reserve(hostel, rt, stay)
    await force_expiry(reservation.id)
    async with SessionLocal() as db:
        await reservation_service.expire_stale(db)
    await send_callback(callback_payload(checkout_id, 0, amount=4500))
    assert await reservation_status(reservation.id) == "EXPIRED"
    p = await row("SELECT status, result_description FROM payments WHERE checkout_request_id=:c", c=checkout_id)
    assert p.status == "SUCCESS" and "LATE_PAYMENT" in p.result_description
