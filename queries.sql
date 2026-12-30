-- Inter-Island Ferry: 12 business queries
-- Reporting date is fixed at 2026-12-29 so results are repeatable.

-- ========== BASIC ==========

-- B1. Which sailings are coming up, so staff can plan boarding?
SELECT trip_id, route_id, vessel_id, departure_time, arrival_time
FROM Trip
WHERE status = 'Scheduled' AND departure_time >= '2026-12-29'
ORDER BY departure_time;

-- B2. Which vessels are unavailable for service?
SELECT vessel_name, registration_no, passenger_capacity, status
FROM Vessel
WHERE status <> 'Active';

-- B3. What are the five most expensive active routes (by base fare)?
SELECT route_id, origin_port_id, destination_port_id, base_fare, est_duration_min
FROM Route
WHERE status = 'Active'
ORDER BY base_fare DESC, route_id
LIMIT 5;

-- B4. Which cancellations were refunded, and how much was returned?
SELECT ticket_no, cancelled_at, fare_amount, refund_amount
FROM Reservation
WHERE status = 'Cancelled' AND refund_amount > 0
ORDER BY cancelled_at DESC;

-- ========== JOINS AND AGGREGATES ==========

-- J1. Which routes earn the most net revenue (payments minus refunds)?
SELECT o.port_name AS origin, d.port_name AS destination,
       ROUND(SUM(CASE p.payment_type WHEN 'Payment' THEN p.amount ELSE -p.amount END), 2) AS net_revenue
FROM Payment p
JOIN Reservation r ON r.reservation_id = p.reservation_id
JOIN Trip t        ON t.trip_id = r.trip_id
JOIN Route rt      ON rt.route_id = t.route_id
JOIN Port o        ON o.port_id = rt.origin_port_id
JOIN Port d        ON d.port_id = rt.destination_port_id
GROUP BY rt.route_id
ORDER BY net_revenue DESC;

-- J2. How full is each sailing that was not cancelled?
SELECT t.trip_id, t.departure_time,
       v.vessel_name AS vessel_name,
       COUNT(r.reservation_id) AS seats_booked,
       v.passenger_capacity,
       ROUND(100.0 * COUNT(r.reservation_id) /
             v.passenger_capacity, 1) AS load_pct
FROM Trip t
JOIN Vessel v ON v.vessel_id = t.vessel_id
LEFT JOIN Reservation r
    ON r.trip_id = t.trip_id
   AND r.status <> 'Cancelled'
WHERE t.status <> 'Cancelled'
GROUP BY t.trip_id
ORDER BY load_pct DESC;

-- J3. Who are our most frequent travellers (loyalty candidates)?
SELECT ps.passenger_id, ps.first_name || ' ' || ps.last_name AS passenger,
       COUNT(*) AS trips_taken, SUM(r.fare_amount) AS total_fares
FROM Passenger ps
JOIN Reservation r ON r.passenger_id = ps.passenger_id
WHERE r.status = 'Checked-in'
GROUP BY ps.passenger_id
HAVING COUNT(*) >= 3
ORDER BY trips_taken DESC, total_fares DESC;

-- J4. Which payment methods do customers use most?
SELECT method, COUNT(*) AS payments, SUM(amount) AS total_collected,
       ROUND(AVG(amount), 2) AS average_payment
FROM Payment
WHERE payment_type = 'Payment'
GROUP BY method
ORDER BY total_collected DESC;

-- ========== ADVANCED ==========

-- A1. How is net cash flow trending month by month? (CTE + window functions)
WITH monthly AS (
    SELECT strftime('%Y-%m', paid_at) AS month,
           SUM(CASE payment_type WHEN 'Payment' THEN amount ELSE -amount END) AS net
    FROM Payment
    GROUP BY month
)
SELECT month, ROUND(net, 2) AS net_revenue,
       ROUND(net - LAG(net) OVER (ORDER BY month), 2) AS change_from_prior,
       ROUND(SUM(net) OVER (ORDER BY month), 2) AS running_total
FROM monthly
ORDER BY month;

-- A2. Who are the top three customers by net spend within each age category? (ranking)
WITH spend AS (
    SELECT r.fare_category, r.passenger_id,
           SUM(CASE p.payment_type WHEN 'Payment' THEN p.amount ELSE -p.amount END) AS net_spend
    FROM Reservation r
    JOIN Payment p ON p.reservation_id = r.reservation_id
    GROUP BY r.fare_category, r.passenger_id
), ranked AS (
    SELECT *, DENSE_RANK() OVER (PARTITION BY fare_category ORDER BY net_spend DESC) AS spend_rank
    FROM spend
)
SELECT k.fare_category, k.spend_rank, ps.first_name || ' ' || ps.last_name AS passenger,
       ROUND(k.net_spend, 2) AS net_spend
FROM ranked k
JOIN Passenger ps ON ps.passenger_id = k.passenger_id
WHERE k.spend_rank <= 3
ORDER BY k.fare_category, k.spend_rank;

-- A3. Which confirmed bookings for upcoming sailings are still not fully paid? (correlated subquery)
SELECT r.ticket_no,
       ps.first_name || ' ' || ps.last_name AS passenger,
       ps.phone,
       t.departure_time,
       r.fare_amount,
       r.fare_amount - COALESCE(
           (
               SELECT SUM(
                   CASE p.payment_type
                       WHEN 'Payment' THEN p.amount
                       WHEN 'Refund' THEN -p.amount
                   END
               )
               FROM Payment p
               WHERE p.reservation_id = r.reservation_id
           ), 0
       ) AS balance_due
FROM Reservation r
JOIN Trip t ON t.trip_id = r.trip_id
JOIN Passenger ps ON ps.passenger_id = r.passenger_id
WHERE r.status = 'Confirmed'
  AND t.status = 'Scheduled'
  AND r.fare_amount - COALESCE(
      (
          SELECT SUM(
              CASE p.payment_type
                  WHEN 'Payment' THEN p.amount
                  WHEN 'Refund' THEN -p.amount
              END
          )
          FROM Payment p
          WHERE p.reservation_id = r.reservation_id
      ), 0
  ) > 0
ORDER BY t.departure_time;

-- A4. Which routes lose more bookings than average to cancellations and no-shows? (CTE + subquery)
WITH route_loss AS (
    SELECT t.route_id, COUNT(*) AS bookings,
           AVG(r.status IN ('Cancelled', 'No-show')) AS loss_rate
    FROM Reservation r
    JOIN Trip t ON t.trip_id = r.trip_id
    GROUP BY t.route_id
)
SELECT o.port_name AS origin, d.port_name AS destination, l.bookings,
       ROUND(100 * l.loss_rate, 1) AS loss_pct
FROM route_loss l
JOIN Route rt ON rt.route_id = l.route_id
JOIN Port o ON o.port_id = rt.origin_port_id
JOIN Port d ON d.port_id = rt.destination_port_id
WHERE l.loss_rate > (SELECT AVG(loss_rate) FROM route_loss)
ORDER BY loss_pct DESC;
