# Reservations (M5 – M9)

## Flow
```
Client ── POST /reservations ──► ReservationService
   1. validate dates, load room type
   2. price the stay ON THE SERVER (nights x rate, rounded up to whole KES)
   3. expire stale holds, pick a free room
   4. INSERT reservation as PENDING  (Postgres EXCLUDE constraint = no double booking)
   5. create payment row (PENDING, reservation_id) + STK push with the server price
Client ── polls GET /reservations/{id}
Daraja ── POST /payments/callback ──► PaymentService.process_callback
   ResultCode 0 and amount matches -> payment SUCCESS, reservation CONFIRMED
   anything else                   -> payment FAILED,  reservation FAILED (room freed)
Sweeper (every 60 s, and on demand when booking) -> PENDING past expires_at -> EXPIRED
```

## Database setup
Migrations are plain SQL, applied in order (psql wants `postgresql://`, not `postgresql+asyncpg://`):
```bash
psql -U postgres -d hostel_booking -f app/database/migrations/001_payments.sql
psql -U postgres -d hostel_booking -f app/database/migrations/002_hostels_inventory.sql
psql -U postgres -d hostel_booking -f app/database/migrations/003_reservations.sql
psql -U postgres -d hostel_booking -f app/database/migrations/004_payments_reservation_fk.sql
```
`003` needs the `btree_gist` extension (ships with PostgreSQL's contrib package).

## Endpoints
| Method | Path | Purpose |
|---|---|---|
| POST/GET | `/hostels`, `/hostels/{id}` | create / read hostels |
| POST | `/hostels/{id}/room-types` | add a room type + nightly price |
| POST | `/hostels/{id}/rooms` | add a physical room |
| GET | `/hostels/{id}/availability?check_in&check_out[&room_type_id]` | free rooms + server quote |
| POST | `/reservations` | hold a room and start the STK push |
| GET | `/reservations/{id}` | status: PENDING / CONFIRMED / FAILED / EXPIRED |

## Running the tests
```bash
createdb hostel_test
uv sync
TEST_DATABASE_URL=postgresql+asyncpg://postgres:PASSWORD@localhost:5432/hostel_test uv run pytest
```
The tests rebuild the schema in the test DB from the migration files and fake the Daraja call.

## Known limits / next steps
- Admin endpoints (create hostel/room) have no authentication yet.
- `POST /payments/stk-push` still accepts a client-supplied amount; disable or protect it before production.
- Daraja callbacks are unsigned: only trust them after matching CheckoutRequestID and amount (done), and reconcile
  stuck PENDING payments with STK Query.
- A payment that arrives after the hold expired is saved as SUCCESS with `LATE_PAYMENT` in `result_description`; it needs a manual refund.
