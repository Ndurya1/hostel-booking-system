import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

# Must be set BEFORE the app is imported (Settings() reads env at import time).
TEST_DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/hostel_test"
)
os.environ["DATABASE_URL"] = TEST_DB
os.environ.setdefault("DARAJA_CONSUMER_KEY", "test-key")
os.environ.setdefault("DARAJA_CONSUMER_SECRET", "test-secret")
os.environ.setdefault("DARAJA_SHORTCODE", "174379")
os.environ.setdefault("DARAJA_PASSKEY", "test-passkey")
os.environ.setdefault("DARAJA_CALLBACK_URL", "https://example.test/payments/callback")

import asyncpg  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.database.connection import SessionLocal  # noqa: E402
from app.hostels.repository import HostelRepository  # noqa: E402
from app.payments.service import payment_service  # noqa: E402

MIGRATIONS = sorted((Path(__file__).parent.parent / "app/database/migrations").glob("*.sql"))


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    """Fresh schema built from the real migration files, once per test run."""
    conn = await asyncpg.connect(TEST_DB.replace("+asyncpg", ""))
    try:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        for sql_file in MIGRATIONS:
            await conn.execute(sql_file.read_text())
    finally:
        await conn.close()


@pytest_asyncio.fixture(autouse=True)
async def _clean():
    async with SessionLocal() as db:
        from sqlalchemy import text
        await db.execute(text("TRUNCATE payments, reservations, rooms, room_types, hostels CASCADE"))
        await db.commit()
    yield


@pytest.fixture
def stay():
    """A future stay: 3 nights."""
    check_in = date.today() + timedelta(days=10)
    return check_in, check_in + timedelta(days=3)


@pytest_asyncio.fixture
async def make_inventory():
    async def _make(rooms: int = 1, price: str = "1500.00"):
        async with SessionLocal() as db:
            repo = HostelRepository(db)
            hostel = await repo.create_hostel(name="Test Hostel", city="Kisii", currency="KES")
            room_type = await repo.create_room_type(
                hostel.id, name="Dorm", capacity=4, price_per_night=Decimal(price)
            )
            for i in range(rooms):
                await repo.create_room(hostel.id, room_type.id, f"R{i + 1}")
            return hostel, room_type
    return _make


@pytest.fixture
def fake_daraja(monkeypatch):
    """Replace the real Safaricom call so tests never touch the network."""
    state = {"counter": 0, "accept": True, "calls": []}

    async def fake_send_stk_push(phone_number, amount, account_reference, transaction_desc):
        state["calls"].append({"phone": phone_number, "amount": amount})
        state["counter"] += 1
        if not state["accept"]:
            return {"ResponseCode": "1", "errorMessage": "rejected"}
        n = state["counter"]
        return {
            "ResponseCode": "0",
            "MerchantRequestID": f"merchant-{n}",
            "CheckoutRequestID": f"ws_CO_test_{n}",
        }

    monkeypatch.setattr(payment_service.daraja, "send_stk_push", fake_send_stk_push)
    return state


def callback_payload(checkout_request_id: str, result_code: int = 0, amount: int | None = None,
                     receipt: str = "TEST123ABC"):
    callback = {
        "MerchantRequestID": "merchant-x",
        "CheckoutRequestID": checkout_request_id,
        "ResultCode": result_code,
        "ResultDesc": "The service request is processed successfully." if result_code == 0
        else "Request cancelled by user",
    }
    if result_code == 0:
        callback["CallbackMetadata"] = {"Item": [
            {"Name": "Amount", "Value": amount},
            {"Name": "MpesaReceiptNumber", "Value": receipt},
            {"Name": "TransactionDate", "Value": 20261204120000},
            {"Name": "PhoneNumber", "Value": 254708374149},
        ]}
    return {"Body": {"stkCallback": callback}}
