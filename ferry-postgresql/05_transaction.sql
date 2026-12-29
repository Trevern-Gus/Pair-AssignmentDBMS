-- Transaction demo: book a seat and take payment as one unit of work.
-- Re-runnable: it first removes the rows left by its own earlier run.
SET search_path = ferry, public;

BEGIN;
DELETE FROM payment WHERE reference_no = 'REF-DEMO-1';
DELETE FROM reservation WHERE ticket_no = 'TKT-DEMO-1';

-- lock the sailing for the length of the booking
SELECT trip_id FROM trip WHERE trip_id = 30 FOR UPDATE;

WITH booking AS (
    INSERT INTO reservation (ticket_no, trip_id, passenger_id, reserved_at, fare_amount)
    SELECT 'TKT-DEMO-1', t.trip_id, p.passenger_id, '2026-12-29 09:00-04', rt.base_fare
    FROM trip t
    JOIN route rt USING (route_id)
    CROSS JOIN LATERAL (
        SELECT passenger_id FROM passenger ps
        WHERE NOT EXISTS (SELECT 1 FROM reservation r
                          WHERE r.trip_id = t.trip_id AND r.passenger_id = ps.passenger_id)
          AND ps.date_of_birth BETWEEN '1962-01-01' AND '2008-12-31'   -- adult
        ORDER BY passenger_id LIMIT 1
    ) p
    WHERE t.trip_id = 30 AND t.status = 'Scheduled'
    RETURNING reservation_id, fare_amount
)
INSERT INTO payment (reservation_id, paid_at, amount, method, reference_no)
SELECT reservation_id, '2026-12-29 09:01-04', fare_amount, 'Card', 'REF-DEMO-1' FROM booking;

-- A bad refund is rejected without losing the booking above
DO $$
BEGIN
    INSERT INTO ferry.payment (reservation_id, amount, payment_type, method)
    SELECT reservation_id, fare_amount + 100, 'Refund', 'Card'
    FROM ferry.reservation WHERE ticket_no = 'TKT-DEMO-1';
    RAISE EXCEPTION 'Test failed: oversized refund was accepted';
EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'Rejected as expected: %', SQLERRM;
END $$;
COMMIT;

SELECT * FROM v_reservation_balance WHERE ticket_no = 'TKT-DEMO-1';
