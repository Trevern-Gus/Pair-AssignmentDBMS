-- Views. Re-runnable.
BEGIN;
SET LOCAL search_path = ferry, public;
DROP VIEW IF EXISTS v_trip_manifest, v_trip_occupancy, v_reservation_balance, v_route_revenue;

CREATE VIEW v_trip_occupancy AS
SELECT t.trip_id, t.departure_time, t.status, v.vessel_name, v.passenger_capacity,
       count(r.reservation_id) AS seats_booked,
       v.passenger_capacity - count(r.reservation_id) AS seats_free,
       round(100.0 * count(r.reservation_id) / v.passenger_capacity, 1) AS load_pct
FROM trip t
JOIN vessel v USING (vessel_id)
LEFT JOIN reservation r ON r.trip_id = t.trip_id AND r.status <> 'Cancelled'
GROUP BY t.trip_id, v.vessel_id;

CREATE VIEW v_trip_manifest AS
SELECT t.trip_id, t.departure_time, r.ticket_no, p.first_name, p.last_name,
       p.id_doc_type, p.id_doc_no, r.fare_category, r.status
FROM reservation r
JOIN trip t USING (trip_id)
JOIN passenger p USING (passenger_id)
WHERE r.status <> 'Cancelled';

CREATE VIEW v_reservation_balance AS
SELECT r.reservation_id, r.ticket_no, r.trip_id, r.passenger_id, r.status, r.fare_amount,
       coalesce(sum(p.amount) FILTER (WHERE p.payment_type = 'Payment'), 0) AS paid,
       coalesce(sum(p.amount) FILTER (WHERE p.payment_type = 'Refund'), 0)  AS refunded,
       r.fare_amount - coalesce(sum(p.amount) FILTER (WHERE p.payment_type = 'Payment'), 0) AS balance_due
FROM reservation r
LEFT JOIN payment p USING (reservation_id)
GROUP BY r.reservation_id;

CREATE VIEW v_route_revenue AS
SELECT rt.route_id, o.port_name AS origin, d.port_name AS destination,
       sum(b.paid - b.refunded) AS net_revenue
FROM v_reservation_balance b
JOIN trip t USING (trip_id)
JOIN route rt USING (route_id)
JOIN port o ON o.port_id = rt.origin_port_id
JOIN port d ON d.port_id = rt.destination_port_id
GROUP BY rt.route_id, o.port_id, d.port_id;
COMMIT;
