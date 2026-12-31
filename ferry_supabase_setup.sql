-- Run in Supabase SQL Editor AFTER the existing ferry schema/functions/triggers.
-- Adds login-role mapping and the read RPCs used by ferry_app.py. No existing data is dropped.
CREATE TABLE IF NOT EXISTS ferry.app_user_role(
 user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 role text NOT NULL CHECK(role IN ('passenger','agent','captain','admin'))
);
ALTER TABLE ferry.app_user_role ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ferry_role_self_read ON ferry.app_user_role;
CREATE POLICY ferry_role_self_read ON ferry.app_user_role FOR SELECT TO authenticated USING(user_id=auth.uid());
CREATE OR REPLACE FUNCTION ferry.current_app_role() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path=ferry,public AS $$
 SELECT role FROM ferry.app_user_role WHERE user_id=auth.uid()
$$;
REVOKE ALL ON FUNCTION ferry.current_app_role() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ferry.current_app_role() TO authenticated;

ALTER TABLE ferry.port ENABLE ROW LEVEL SECURITY;
ALTER TABLE ferry.vessel ENABLE ROW LEVEL SECURITY;
ALTER TABLE ferry.route ENABLE ROW LEVEL SECURITY;
ALTER TABLE ferry.trip ENABLE ROW LEVEL SECURITY;
ALTER TABLE ferry.passenger ENABLE ROW LEVEL SECURITY;
ALTER TABLE ferry.reservation ENABLE ROW LEVEL SECURITY;
ALTER TABLE ferry.payment ENABLE ROW LEVEL SECURITY;

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['port','vessel','route','trip'] LOOP
  EXECUTE format('DROP POLICY IF EXISTS ferry_read_%I ON ferry.%I',t,t);
  EXECUTE format('CREATE POLICY ferry_read_%I ON ferry.%I FOR SELECT TO authenticated USING (ferry.current_app_role() IN (''passenger'',''agent'',''captain'',''admin''))',t,t);
 END LOOP;
END $$;
DROP POLICY IF EXISTS ferry_passenger_select ON ferry.passenger;
CREATE POLICY ferry_passenger_select ON ferry.passenger FOR SELECT TO authenticated USING(ferry.current_app_role() IN ('agent','admin'));
DROP POLICY IF EXISTS ferry_passenger_insert ON ferry.passenger;
CREATE POLICY ferry_passenger_insert ON ferry.passenger FOR INSERT TO authenticated WITH CHECK(ferry.current_app_role() IN ('agent','admin'));
DROP POLICY IF EXISTS ferry_passenger_update ON ferry.passenger;
CREATE POLICY ferry_passenger_update ON ferry.passenger FOR UPDATE TO authenticated USING(ferry.current_app_role() IN ('agent','admin')) WITH CHECK(ferry.current_app_role() IN ('agent','admin'));

DROP POLICY IF EXISTS ferry_reservation_select ON ferry.reservation;
CREATE POLICY ferry_reservation_select ON ferry.reservation FOR SELECT TO authenticated USING(ferry.current_app_role() IN ('agent','captain','admin'));
DROP POLICY IF EXISTS ferry_reservation_insert ON ferry.reservation;
CREATE POLICY ferry_reservation_insert ON ferry.reservation FOR INSERT TO authenticated WITH CHECK(ferry.current_app_role() IN ('agent','admin'));
DROP POLICY IF EXISTS ferry_reservation_update ON ferry.reservation;
CREATE POLICY ferry_reservation_update ON ferry.reservation FOR UPDATE TO authenticated USING(ferry.current_app_role() IN ('agent','captain','admin')) WITH CHECK(ferry.current_app_role() IN ('agent','captain','admin'));

DROP POLICY IF EXISTS ferry_payment_select ON ferry.payment;
CREATE POLICY ferry_payment_select ON ferry.payment FOR SELECT TO authenticated USING(ferry.current_app_role() IN ('agent','admin'));
DROP POLICY IF EXISTS ferry_payment_insert ON ferry.payment;
CREATE POLICY ferry_payment_insert ON ferry.payment FOR INSERT TO authenticated WITH CHECK(ferry.current_app_role() IN ('agent','admin'));

CREATE OR REPLACE VIEW ferry.vw_reservation_details AS
SELECT r.reservation_id,r.ticket_no,r.status,r.fare_category,r.fare_amount,
 p.first_name||' '||p.last_name AS passenger_name,o.port_name AS origin,d.port_name AS destination,t.departure_time
FROM ferry.reservation r JOIN ferry.passenger p USING(passenger_id)
JOIN ferry.trip t USING(trip_id) JOIN ferry.route rt USING(route_id)
JOIN ferry.port o ON o.port_id=rt.origin_port_id JOIN ferry.port d ON d.port_id=rt.destination_port_id;
ALTER VIEW ferry.vw_reservation_details SET (security_invoker = true);

CREATE OR REPLACE FUNCTION ferry.list_scheduled_trips()
RETURNS TABLE(trip_id integer,origin text,destination text,departure_time timestamptz,arrival_time timestamptz,vessel_name text,passenger_capacity integer,base_fare numeric,available_seats bigint)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=ferry,public AS $$
 SELECT t.trip_id,o.port_name,d.port_name,t.departure_time,t.arrival_time,v.vessel_name,v.passenger_capacity,rt.base_fare,
 v.passenger_capacity-count(r.reservation_id) AS available_seats
 FROM ferry.trip t JOIN ferry.route rt USING(route_id)
 JOIN ferry.port o ON o.port_id=rt.origin_port_id JOIN ferry.port d ON d.port_id=rt.destination_port_id
 JOIN ferry.vessel v USING(vessel_id)
 LEFT JOIN ferry.reservation r ON r.trip_id=t.trip_id AND r.status<>'Cancelled'
 WHERE t.status='Scheduled' AND rt.status='Active' AND v.status='Active'
 GROUP BY t.trip_id,o.port_name,d.port_name,v.vessel_name,v.passenger_capacity,rt.base_fare
 ORDER BY t.departure_time
$$;
CREATE OR REPLACE FUNCTION ferry.get_reservation_balance(p_reservation_id integer)
RETURNS TABLE(reservation_id integer,fare_amount numeric,net_paid numeric,balance numeric)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=ferry,public AS $$
 SELECT r.reservation_id,r.fare_amount,
 COALESCE(SUM(CASE WHEN p.payment_type='Payment' THEN p.amount ELSE -p.amount END),0),
 r.fare_amount-COALESCE(SUM(CASE WHEN p.payment_type='Payment' THEN p.amount ELSE -p.amount END),0)
 FROM ferry.reservation r LEFT JOIN ferry.payment p USING(reservation_id)
 WHERE r.reservation_id=p_reservation_id GROUP BY r.reservation_id,r.fare_amount
$$;
CREATE OR REPLACE FUNCTION ferry.route_revenue_report(p_start_date date,p_end_date date)
RETURNS TABLE(route text,payment_date date,net_revenue numeric)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=ferry,public AS $$
 SELECT o.port_name||' -> '||d.port_name,p.paid_at::date,
 SUM(CASE WHEN p.payment_type='Payment' THEN p.amount ELSE -p.amount END)
 FROM ferry.payment p JOIN ferry.reservation r USING(reservation_id)
 JOIN ferry.trip t USING(trip_id) JOIN ferry.route rt USING(route_id)
 JOIN ferry.port o ON o.port_id=rt.origin_port_id JOIN ferry.port d ON d.port_id=rt.destination_port_id
 WHERE p.paid_at::date BETWEEN p_start_date AND p_end_date
 GROUP BY o.port_name,d.port_name,p.paid_at::date ORDER BY p.paid_at::date
$$;

GRANT USAGE ON SCHEMA ferry TO authenticated;
GRANT SELECT ON ferry.app_user_role,ferry.vw_reservation_details TO authenticated;
GRANT SELECT,INSERT,UPDATE ON ferry.port,ferry.vessel,ferry.route,ferry.trip,ferry.passenger,ferry.reservation,ferry.payment TO authenticated;
GRANT EXECUTE ON FUNCTION ferry.list_scheduled_trips() TO authenticated;
GRANT EXECUTE ON FUNCTION ferry.get_reservation_balance(integer) TO authenticated;
GRANT EXECUTE ON FUNCTION ferry.route_revenue_report(date,date) TO authenticated;

-- After creating an Auth user, assign its UUID and role:
-- INSERT INTO ferry.app_user_role(user_id,role) VALUES('AUTH-USER-UUID','admin');

-- Refresh PostgREST so the new view and RPC functions become visible to the API.
NOTIFY pgrst, 'reload schema';
