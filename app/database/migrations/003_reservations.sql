-- Reservations + database-level double-booking protection.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE IF NOT EXISTS reservations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hostel_id UUID NOT NULL REFERENCES hostels(id),
    room_id UUID NOT NULL REFERENCES rooms(id),
    customer_name VARCHAR(120) NOT NULL,
    customer_phone VARCHAR(20) NOT NULL,
    customer_email VARCHAR(255),
    check_in DATE NOT NULL,
    check_out DATE NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    quoted_amount NUMERIC(12, 2) NOT NULL,
    currency CHAR(3) NOT NULL DEFAULT 'KES',
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT reservations_valid_stay CHECK (check_out > check_in),
    CONSTRAINT reservations_valid_status CHECK (
        status IN ('PENDING', 'CONFIRMED', 'EXPIRED', 'CANCELLED', 'FAILED')
    ),

    -- [check_in, check_out): the check-out day is free for the next guest.
    stay DATERANGE GENERATED ALWAYS AS (daterange(check_in, check_out, '[)')) STORED,

    -- The guarantee: the same room can never have two active reservations
    -- with overlapping dates, no matter how many requests race each other.
    CONSTRAINT no_double_booking EXCLUDE USING gist (
        room_id WITH =,
        stay WITH &&
    ) WHERE (status IN ('PENDING', 'CONFIRMED'))
);

CREATE INDEX IF NOT EXISTS idx_reservations_status_expiry
    ON reservations(status, expires_at);
