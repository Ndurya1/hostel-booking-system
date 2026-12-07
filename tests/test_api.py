from datetime import date, timedelta

import httpx
import pytest_asyncio

from app.main import app
from tests.conftest import callback_payload


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_full_booking_flow_over_http(client, fake_daraja):
    h = (await client.post("/hostels", json={"name": "Lake View", "city": "Kisii"})).json()
    rt = (await client.post(f"/hostels/{h['id']}/room-types",
                            json={"name": "Dorm", "capacity": 4, "price_per_night": "1500"})).json()
    await client.post(f"/hostels/{h['id']}/rooms", json={"room_type_id": rt["id"], "label": "D1"})

    ci = date.today() + timedelta(days=7)
    co = ci + timedelta(days=2)

    avail = (await client.get(f"/hostels/{h['id']}/availability",
                              params={"check_in": ci.isoformat(), "check_out": co.isoformat()})).json()
    assert avail[0]["rooms_available"] == 1 and avail[0]["total_amount"] == "3000"

    body = {"hostel_id": h["id"], "room_type_id": rt["id"], "check_in": ci.isoformat(),
            "check_out": co.isoformat(), "customer_name": "Muhammad", "customer_phone": "254708374149"}
    created = await client.post("/reservations", json=body)
    assert created.status_code == 201
    reservation = created.json()["reservation"]
    checkout_id = created.json()["checkout_request_id"]
    assert reservation["status"] == "PENDING"

    # second guest, same dates, only one room -> 409
    assert (await client.post("/reservations", json=body)).status_code == 409

    cb = await client.post("/payments/callback", json=callback_payload(checkout_id, 0, amount=3000))
    assert cb.json() == {"ResultCode": 0, "ResultDesc": "Accepted"}
    assert (await client.get(f"/reservations/{reservation['id']}")).json()["status"] == "CONFIRMED"


async def test_client_cannot_set_the_price(client, fake_daraja):
    h = (await client.post("/hostels", json={"name": "H"})).json()
    rt = (await client.post(f"/hostels/{h['id']}/room-types",
                            json={"name": "Single", "price_per_night": "2000"})).json()
    await client.post(f"/hostels/{h['id']}/rooms", json={"room_type_id": rt["id"], "label": "S1"})
    ci = date.today() + timedelta(days=3)
    body = {"hostel_id": h["id"], "room_type_id": rt["id"], "check_in": ci.isoformat(),
            "check_out": (ci + timedelta(days=1)).isoformat(), "customer_name": "x",
            "customer_phone": "254708374149", "amount": 1, "quoted_amount": 1}   # ignored extras
    res = (await client.post("/reservations", json=body)).json()
    assert res["reservation"]["quoted_amount"] == "2000.00"
    assert fake_daraja["calls"][0]["amount"] == 2000


async def test_bad_phone_number_rejected(client, fake_daraja):
    body = {"hostel_id": "00000000-0000-0000-0000-000000000000",
            "room_type_id": "00000000-0000-0000-0000-000000000000",
            "check_in": "2030-01-01", "check_out": "2030-01-02",
            "customer_name": "x", "customer_phone": "0708374149"}
    assert (await client.post("/reservations", json=body)).status_code == 422
