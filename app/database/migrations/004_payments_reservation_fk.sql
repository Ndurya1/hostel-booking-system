-- Link a payment to the reservation it pays for.
ALTER TABLE payments
    ADD COLUMN IF NOT EXISTS reservation_id UUID REFERENCES reservations(id);

CREATE INDEX IF NOT EXISTS idx_payments_reservation ON payments(reservation_id);

-- One local row per Daraja CheckoutRequestID (helps duplicate-callback safety).
CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_checkout_request_id
    ON payments(checkout_request_id)
    WHERE checkout_request_id IS NOT NULL;
