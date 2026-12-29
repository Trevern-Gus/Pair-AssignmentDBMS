"""Interactive ferry reservation interface for PostgreSQL."""
import argparse
from datetime import date, datetime
from decimal import Decimal
from getpass import getpass

import psycopg
from psycopg.rows import dict_row


def add_reservation(conn, trip_id, passenger_id, category):
    """Create a booking using the route fare and the selected category."""
    factors = {"Adult": Decimal("1"), "Child": Decimal("0.5"), "Senior": Decimal("0.75")}
    if category not in factors:
        raise ValueError("Choose Adult, Child or Senior.")
    with conn.transaction():
        row = conn.execute(
            """SELECT rt.base_fare FROM ferry.trip t
               JOIN ferry.route rt USING (route_id)
               WHERE t.trip_id = %s AND t.status = 'Scheduled'""",
            (trip_id,),
        ).fetchone()
        if not row:
            raise ValueError("Scheduled trip not found.")
        fare = (row["base_fare"] * factors[category]).quantize(Decimal("0.01"))
        return conn.execute(
            """INSERT INTO ferry.reservation
               (trip_id, passenger_id, fare_category, fare_amount)
               VALUES (%s, %s, %s, %s)
               RETURNING reservation_id, ticket_no, fare_amount, status""",
            (trip_id, passenger_id, category, fare),
        ).fetchone()


def search_reservations(conn, term):
    """Find a ticket or passenger by name."""
    pattern = f"%{term}%"
    return conn.execute(
        """SELECT r.reservation_id, r.ticket_no, p.first_name, p.last_name,
                  r.trip_id, r.status, r.fare_amount
           FROM ferry.reservation r JOIN ferry.passenger p USING (passenger_id)
           WHERE r.ticket_no ILIKE %s OR
                 (p.first_name || ' ' || p.last_name) ILIKE %s
           ORDER BY r.reservation_id LIMIT 50""",
        (pattern, pattern),
    ).fetchall()


def update_reservation(conn, ticket_no, status):
    """Mark a confirmed reservation as checked in or a no-show."""
    if status not in ("Checked-in", "No-show"):
        raise ValueError("Choose Checked-in or No-show.")
    with conn.transaction():
        row = conn.execute(
            """UPDATE ferry.reservation SET status = %s
               WHERE ticket_no = %s AND status = 'Confirmed'
               RETURNING ticket_no, status""",
            (status, ticket_no),
        ).fetchone()
        if not row:
            raise ValueError("Confirmed ticket not found.")
        return row


def revenue_report(conn, start, end):
    """Net payments by route over an inclusive date range."""
    if end < start:
        raise ValueError("End date must be on or after start date.")
    return conn.execute(
        """SELECT o.port_name AS origin, d.port_name AS destination,
                  SUM(CASE p.payment_type WHEN 'Payment' THEN p.amount
                           ELSE -p.amount END) AS net_revenue
           FROM ferry.payment p
           JOIN ferry.reservation r USING (reservation_id)
           JOIN ferry.trip t USING (trip_id)
           JOIN ferry.route rt USING (route_id)
           JOIN ferry.port o ON o.port_id = rt.origin_port_id
           JOIN ferry.port d ON d.port_id = rt.destination_port_id
           WHERE p.paid_at >= %s::date
             AND p.paid_at < (%s::date + INTERVAL '1 day')
           GROUP BY o.port_name, d.port_name ORDER BY net_revenue DESC""",
        (start, end),
    ).fetchall()


def show(result):
    if isinstance(result, dict):
        print(" | ".join(f"{key}: {value}" for key, value in result.items()))
    elif result:
        for row in result:
            show(row)
    else:
        print("No results.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default="ferry_test")
    parser.add_argument("--user", default="postgres")
    parser.add_argument("--host", default="localhost")
    args = parser.parse_args()
    password = getpass("PostgreSQL password: ")
    try:
        with psycopg.connect(host=args.host, dbname=args.database, user=args.user,
                             password=password, row_factory=dict_row,
                             autocommit=True) as conn:
            print("Connected to the ferry database.")
            while True:
                print("\n1. Add reservation\n2. Search reservations\n"
                      "3. Update reservation\n4. Route revenue report\n0. Exit")
                choice = input("Choice: ").strip()
                try:
                    if choice == "0":
                        break
                    if choice == "1":
                        show(add_reservation(conn, int(input("Trip ID: ")),
                                             int(input("Passenger ID: ")),
                                             input("Fare category (Adult/Child/Senior): ").strip()))
                    elif choice == "2":
                        show(search_reservations(conn, input("Ticket or passenger name: ").strip()))
                    elif choice == "3":
                        show(update_reservation(conn, input("Ticket number: ").strip(),
                                                input("New status (Checked-in/No-show): ").strip()))
                    elif choice == "4":
                        start = date.fromisoformat(input("Start date (YYYY-MM-DD): ").strip())
                        end = date.fromisoformat(input("End date (YYYY-MM-DD): ").strip())
                        show(revenue_report(conn, start, end))
                    else:
                        print("Choose a menu number.")
                except (ValueError, psycopg.Error) as exc:
                    print(f"Could not complete operation: {exc}")
    except psycopg.Error as exc:
        print(f"Database connection failed: {exc}")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
