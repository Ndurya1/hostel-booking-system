-- Hostels and bookable inventory.
-- Model used: guests reserve a whole ROOM. If you later sell individual beds,
-- add a `beds` table pointing at rooms and move reservations.room_id -> bed_id.

CREATE TABLE IF NOT EXISTS hostels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(150) NOT NULL,
    address VARCHAR(255),
    city VARCHAR(100),
    currency CHAR(3) NOT NULL DEFAULT 'KES',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS room_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hostel_id UUID NOT NULL REFERENCES hostels(id),
    name VARCHAR(100) NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 1 CHECK (capacity > 0),
    price_per_night NUMERIC(12, 2) NOT NULL CHECK (price_per_night > 0),
    UNIQUE (hostel_id, name)
);

CREATE TABLE IF NOT EXISTS rooms (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hostel_id UUID NOT NULL REFERENCES hostels(id),
    room_type_id UUID NOT NULL REFERENCES room_types(id),
    label VARCHAR(50) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (hostel_id, label)
);

CREATE INDEX IF NOT EXISTS idx_rooms_type ON rooms(room_type_id);
