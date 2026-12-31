-- LOCAL REBUILD: Inter-Island Ferry Reservation System
-- WARNING: DROPS and recreates the ferry schema, deleting all data currently in it.
-- Run only in a disposable/local PostgreSQL database or a fresh Supabase project.
-- After this script, run ferry_sample_data.sql to load fictional sample records.

-- Inter-Island Ferry Reservation: PostgreSQL schema (14+)
-- Re-runnable: drops and rebuilds the "ferry" schema (any data in it is lost).
BEGIN;
DROP SCHEMA IF EXISTS ferry CASCADE;
CREATE SCHEMA ferry;
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;
SET LOCAL search_path = ferry, public;

CREATE TYPE vessel_status      AS ENUM ('Active','Maintenance','Retired');
CREATE TYPE route_status       AS ENUM ('Active','Suspended');
CREATE TYPE trip_status        AS ENUM ('Scheduled','Departed','Completed','Cancelled');
CREATE TYPE id_document        AS ENUM ('Passport','National ID','Driver Licence');
CREATE TYPE fare_category      AS ENUM ('Adult','Child','Senior');
CREATE TYPE reservation_status AS ENUM ('Confirmed','Checked-in','Cancelled','No-show');
CREATE TYPE payment_type       AS ENUM ('Payment','Refund');
CREATE TYPE payment_method     AS ENUM ('Cash','Card','Bank transfer','Mobile');
CREATE DOMAIN money_amount AS numeric(8,2) CHECK (VALUE >= 0);

CREATE TABLE port (
    port_id   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    port_name text NOT NULL UNIQUE CHECK (btrim(port_name) <> ''),
    island    text NOT NULL,
    address   text
);

CREATE TABLE vessel (
    vessel_id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    vessel_name        text NOT NULL,
    registration_no    integer NOT NULL UNIQUE,
    passenger_capacity integer NOT NULL CHECK (passenger_capacity > 0),
    status             vessel_status NOT NULL DEFAULT 'Active'
);

CREATE TABLE route (
    route_id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    origin_port_id      integer NOT NULL REFERENCES port,
    destination_port_id integer NOT NULL REFERENCES port,
    est_duration_min    integer NOT NULL CHECK (est_duration_min > 0),
    base_fare           money_amount NOT NULL,
    status              route_status NOT NULL DEFAULT 'Active',
    CONSTRAINT route_distinct_ports CHECK (origin_port_id <> destination_port_id),
    CONSTRAINT route_unique_pair UNIQUE (origin_port_id, destination_port_id)
);

CREATE TABLE trip (
    trip_id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    route_id       integer NOT NULL REFERENCES route,
    vessel_id      integer NOT NULL REFERENCES vessel,
    departure_time timestamptz NOT NULL,
    arrival_time   timestamptz NOT NULL,
    status         trip_status NOT NULL DEFAULT 'Scheduled',
    CONSTRAINT trip_times CHECK (arrival_time > departure_time),
    -- a vessel cannot be on two sailings at once
    CONSTRAINT trip_no_vessel_overlap EXCLUDE USING gist
        (vessel_id WITH =, tstzrange(departure_time, arrival_time) WITH &&)
        WHERE (status <> 'Cancelled')
);

CREATE TABLE passenger (
    passenger_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    first_name    text NOT NULL CHECK (btrim(first_name) <> ''),
    last_name     text NOT NULL CHECK (btrim(last_name) <> ''),
    date_of_birth date NOT NULL CHECK (date_of_birth <= CURRENT_DATE),
    email         text CHECK (email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
    phone         text,
    id_doc_type   id_document NOT NULL,
    id_doc_no     text NOT NULL,
    CONSTRAINT uq_passenger_doc UNIQUE (id_doc_type, id_doc_no)
);
CREATE UNIQUE INDEX uq_passenger_email ON passenger (lower(email));

CREATE SEQUENCE ticket_seq;
CREATE TABLE reservation (
    reservation_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_no      text NOT NULL UNIQUE
                   DEFAULT 'TKT-' || lpad(nextval('ferry.ticket_seq')::text, 5, '0'),
    trip_id        integer NOT NULL REFERENCES trip,
    passenger_id   integer NOT NULL REFERENCES passenger,
    reserved_at    timestamptz NOT NULL DEFAULT now(),
    fare_category  fare_category NOT NULL DEFAULT 'Adult',
    fare_amount    money_amount NOT NULL,
    status         reservation_status NOT NULL DEFAULT 'Confirmed',
    cancelled_at   timestamptz,
    refund_amount  money_amount NOT NULL DEFAULT 0,
    CONSTRAINT cancel_date_matches CHECK ((status = 'Cancelled') = (cancelled_at IS NOT NULL)),
    CONSTRAINT refund_only_if_cancelled CHECK (refund_amount = 0 OR status = 'Cancelled'),
    CONSTRAINT refund_within_fare CHECK (refund_amount <= fare_amount),
    CONSTRAINT cancel_after_booking CHECK (cancelled_at >= reserved_at)
);
-- one live booking per passenger per sailing
CREATE UNIQUE INDEX uq_active_booking ON reservation (trip_id, passenger_id)
    WHERE status <> 'Cancelled';

CREATE TABLE payment (
    payment_id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reservation_id integer NOT NULL REFERENCES reservation,
    paid_at        timestamptz NOT NULL DEFAULT now(),
    amount         money_amount NOT NULL CHECK (amount > 0),
    payment_type   payment_type NOT NULL DEFAULT 'Payment',
    method         payment_method NOT NULL,
    reference_no   text UNIQUE
);

CREATE INDEX ix_trip_route ON trip (route_id);
CREATE INDEX ix_trip_departure ON trip (departure_time);
CREATE INDEX ix_reservation_passenger ON reservation (passenger_id);
CREATE INDEX ix_payment_reservation ON payment (reservation_id);

-- Rules that span tables need triggers
CREATE FUNCTION check_reservation() RETURNS trigger LANGUAGE plpgsql
SET search_path = ferry, public AS $$
DECLARE t trip%ROWTYPE; seats integer; taken integer;
BEGIN
    IF NEW.status = 'Cancelled' THEN RETURN NEW; END IF;
    -- lock the sailing so two bookings cannot both take the last seat
    SELECT * INTO t FROM trip WHERE trip_id = NEW.trip_id FOR UPDATE;
    IF t.status = 'Cancelled' THEN
        RAISE EXCEPTION 'Trip % is cancelled', NEW.trip_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.reserved_at > t.departure_time THEN
        RAISE EXCEPTION 'Booking is after departure of trip %', NEW.trip_id USING ERRCODE = 'check_violation';
    END IF;
    SELECT passenger_capacity INTO seats FROM vessel WHERE vessel_id = t.vessel_id;
    SELECT count(*) INTO taken FROM reservation
     WHERE trip_id = NEW.trip_id AND status <> 'Cancelled'
       AND reservation_id <> NEW.reservation_id;
    IF taken >= seats THEN
        RAISE EXCEPTION 'Trip % is full (% seats)', NEW.trip_id, seats USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_check_reservation BEFORE INSERT OR UPDATE OF trip_id, status ON reservation
    FOR EACH ROW EXECUTE FUNCTION check_reservation();

CREATE FUNCTION check_refund() RETURNS trigger LANGUAGE plpgsql
SET search_path = ferry, public AS $$
BEGIN
    PERFORM 1 FROM reservation WHERE reservation_id = NEW.reservation_id FOR UPDATE;
    IF NEW.amount > (SELECT coalesce(sum(CASE payment_type WHEN 'Payment' THEN amount ELSE -amount END), 0)
                       FROM payment WHERE reservation_id = NEW.reservation_id) THEN
        RAISE EXCEPTION 'Refund exceeds amount paid on reservation %', NEW.reservation_id
              USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_check_refund BEFORE INSERT ON payment
    FOR EACH ROW WHEN (NEW.payment_type = 'Refund') EXECUTE FUNCTION check_refund();
COMMIT;
