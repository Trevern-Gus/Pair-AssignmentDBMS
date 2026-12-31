"""SQLite prototype for the Inter-Island Ferry Reservation system.

Expected layout:
    project/
        Inter-Island-Ferry-Reservation.db
        ferry_sqlite_app.py

Uses Python's built-in sqlite3 module; no third-party packages required.
"""

import logging
import sqlite3
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "Inter-Island-Ferry-Reservation.db"
LOG_PATH = ROOT / "sqlite_application.log"

logger = logging.getLogger("ferry.sqlite")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)


def logged_operation(function):
    """Log operation names and non-sensitive result summaries."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        logger.info("operation_start name=%s", function.__name__)
        try:
            result = function(*args, **kwargs)
        except Exception as error:
            logger.exception("operation_failed name=%s error_type=%s",
                             function.__name__, type(error).__name__)
            raise
        summary = f"rows={len(result)}" if isinstance(result, list) else f"result_type={type(result).__name__}"
        logger.info("operation_complete name=%s %s", function.__name__, summary)
        return result
    return wrapped


@contextmanager
def _connect():
    """Open a connection, enforce foreign keys and commit/rollback as a unit."""
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Database not found: {DB_PATH}. Place Inter-Island-Ferry-Reservation.db "
            "in the same folder as this Python file."
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _money(value):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ValueError("Enter a valid monetary amount.")
    if amount < 0:
        raise ValueError("Amount cannot be negative.")
    return amount


# Passenger operations
@logged_operation
def create_passenger(first_name, last_name, date_of_birth, id_doc_type,
                    id_doc_no, phone=None, email=None):
    allowed = ("Passport", "National ID", "Driver Licence")
    if id_doc_type not in allowed:
        raise ValueError("Document type must be Passport, National ID or Driver Licence.")
    with _connect() as conn:
        cursor = conn.execute(
            """INSERT INTO passenger
               (first_name, last_name, date_of_birth, email, phone, id_doc_type, id_doc_no)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (first_name.strip(), last_name.strip(), date_of_birth,
             email or None, phone or None, id_doc_type, id_doc_no.strip()),
        )
        return cursor.lastrowid


@logged_operation
def search_passengers(term):
    pattern = f"%{term.strip()}%"
    with _connect() as conn:
        rows = conn.execute(
            """SELECT passenger_id, first_name, last_name, phone, email
               FROM passenger
               WHERE first_name LIKE ? OR last_name LIKE ? OR email LIKE ? OR phone LIKE ?
               ORDER BY last_name, first_name LIMIT 50""",
            (pattern,) * 4,
        ).fetchall()
        return [dict(row) for row in rows]


@logged_operation
def update_passenger_contact(passenger_id, phone, email):
    with _connect() as conn:
        cursor = conn.execute(
            "UPDATE passenger SET phone = ?, email = ? WHERE passenger_id = ?",
            (phone or None, email or None, passenger_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Passenger not found.")
        return cursor.rowcount


# Trip and reservation operations
@logged_operation
def list_scheduled_trips():
    with _connect() as conn:
        rows = conn.execute(
            """SELECT t.trip_id, o.port_name AS origin, d.port_name AS destination,
                      t.departure_time, t.arrival_time, v.vessel_name,
                      v.passenger_capacity, rt.base_fare,
                      v.passenger_capacity - (
                          SELECT COUNT(*) FROM reservation r
                          WHERE r.trip_id = t.trip_id AND r.status <> 'Cancelled'
                      ) AS available_seats
               FROM trip t
               JOIN route rt ON rt.route_id = t.route_id
               JOIN port o ON o.port_id = rt.origin_port_id
               JOIN port d ON d.port_id = rt.destination_port_id
               JOIN vessel v ON v.vessel_id = t.vessel_id
               WHERE t.status = 'Scheduled' AND rt.status = 'Active' AND v.status = 'Active'
               ORDER BY t.departure_time"""
        ).fetchall()
        return [dict(row) for row in rows]


@logged_operation
def add_reservation(trip_id, passenger_id, category="Adult"):
    factors = {"Adult": Decimal("1.00"), "Child": Decimal("0.50"), "Senior": Decimal("0.75")}
    if category not in factors:
        raise ValueError("Choose Adult, Child or Senior.")
    with _connect() as conn:
        trip = conn.execute(
            """SELECT rt.base_fare, t.status AS trip_status, rt.status AS route_status,
                      v.status AS vessel_status
               FROM trip t JOIN route rt ON rt.route_id = t.route_id
               JOIN vessel v ON v.vessel_id = t.vessel_id WHERE t.trip_id = ?""",
            (trip_id,),
        ).fetchone()
        if trip is None:
            raise ValueError("Trip not found.")
        if trip["trip_status"] != "Scheduled":
            raise ValueError("Only scheduled trips can be booked.")
        if trip["route_status"] != "Active":
            raise ValueError("This route is not active.")
        if trip["vessel_status"] != "Active":
            raise ValueError("The vessel is not active.")
        if conn.execute("SELECT 1 FROM passenger WHERE passenger_id = ?", (passenger_id,)).fetchone() is None:
            raise ValueError("Passenger not found.")

        fare = (Decimal(str(trip["base_fare"])) * factors[category]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        # SQLite schema requires ticket_no and does not define a default for it.
        ticket_no = f"TKT-{uuid4().hex[:10].upper()}"
        cursor = conn.execute(
            """INSERT INTO reservation
               (ticket_no, trip_id, passenger_id, fare_category, fare_amount)
               VALUES (?, ?, ?, ?, ?)""",
            (ticket_no, trip_id, passenger_id, category, str(fare)),
        )
        return {"reservation_id": cursor.lastrowid, "ticket_no": ticket_no,
                "fare_amount": str(fare), "status": "Confirmed"}


@logged_operation
def search_reservations(term):
    pattern = f"%{term.strip()}%"
    with _connect() as conn:
        rows = conn.execute(
            """SELECT r.reservation_id, r.ticket_no, p.first_name, p.last_name,
                      r.trip_id, t.departure_time, r.fare_category, r.fare_amount, r.status
               FROM reservation r JOIN passenger p ON p.passenger_id = r.passenger_id
               JOIN trip t ON t.trip_id = r.trip_id
               WHERE r.ticket_no LIKE ? OR (p.first_name || ' ' || p.last_name) LIKE ?
               ORDER BY r.reservation_id LIMIT 50""",
            (pattern, pattern),
        ).fetchall()
        return [dict(row) for row in rows]


@logged_operation
def update_reservation(ticket_no, new_status):
    if new_status not in ("Checked-in", "No-show"):
        raise ValueError("Choose Checked-in or No-show.")
    with _connect() as conn:
        cursor = conn.execute(
            """UPDATE reservation SET status = ?
               WHERE ticket_no = ? AND status = 'Confirmed'""",
            (new_status, ticket_no.strip()),
        )
        if cursor.rowcount == 0:
            raise ValueError("Confirmed ticket not found.")
        return {"ticket_no": ticket_no, "status": new_status}


@logged_operation
def cancel_reservation(ticket_no, refund_amount=0, method="Cash"):
    """Cancel a confirmed booking and optionally create a refund payment."""
    refund = _money(refund_amount)
    methods = ("Cash", "Card", "Bank transfer", "Mobile")
    if method not in methods:
        raise ValueError("Choose Cash, Card, Bank transfer or Mobile.")
    with _connect() as conn:
        reservation = conn.execute(
            "SELECT reservation_id, fare_amount, status FROM reservation WHERE ticket_no = ?",
            (ticket_no.strip(),),
        ).fetchone()
        if reservation is None:
            raise ValueError("Ticket not found.")
        if reservation["status"] != "Confirmed":
            raise ValueError("Only confirmed reservations can be cancelled.")
        if refund > Decimal(str(reservation["fare_amount"])):
            raise ValueError("Refund cannot exceed the reservation fare.")

        # The schema's refund trigger checks that the refund does not exceed
        # the net amount paid so far. Both changes occur in this transaction.
        conn.execute(
            """UPDATE reservation SET status = 'Cancelled',
                      cancelled_at = CURRENT_TIMESTAMP, refund_amount = ?
               WHERE reservation_id = ?""",
            (str(refund), reservation["reservation_id"]),
        )
        if refund > 0:
            conn.execute(
                """INSERT INTO payment
                   (reservation_id, amount, payment_type, method, reference_no)
                   VALUES (?, ?, 'Refund', ?, ?)""",
                (reservation["reservation_id"], str(refund), method,
                 f"REF-{uuid4().hex[:12].upper()}"),
            )
        return {"ticket_no": ticket_no, "status": "Cancelled", "refund_amount": str(refund)}


# Payment and reporting operations
@logged_operation
def record_payment(reservation_id, amount, method):
    payment_amount = _money(amount)
    if payment_amount <= 0:
        raise ValueError("Payment must be greater than zero.")
    if method not in ("Cash", "Card", "Bank transfer", "Mobile"):
        raise ValueError("Choose Cash, Card, Bank transfer or Mobile.")
    with _connect() as conn:
        reservation = conn.execute(
            "SELECT status FROM reservation WHERE reservation_id = ?", (reservation_id,)
        ).fetchone()
        if reservation is None:
            raise ValueError("Reservation not found.")
        if reservation["status"] == "Cancelled":
            raise ValueError("Cannot pay for a cancelled reservation.")
        reference_no = f"PAY-{uuid4().hex[:12].upper()}"
        cursor = conn.execute(
            """INSERT INTO payment
               (reservation_id, amount, payment_type, method, reference_no)
               VALUES (?, ?, 'Payment', ?, ?)""",
            (reservation_id, str(payment_amount), method, reference_no),
        )
        return {"payment_id": cursor.lastrowid, "reference_no": reference_no,
                "amount": str(payment_amount)}


@logged_operation
def reservation_balance(reservation_id):
    with _connect() as conn:
        row = conn.execute(
            """SELECT r.reservation_id, r.ticket_no, r.fare_amount,
                      COALESCE(SUM(CASE p.payment_type WHEN 'Payment' THEN p.amount
                                                       WHEN 'Refund' THEN -p.amount END), 0) AS net_paid
               FROM reservation r LEFT JOIN payment p ON p.reservation_id = r.reservation_id
               WHERE r.reservation_id = ?
               GROUP BY r.reservation_id, r.ticket_no, r.fare_amount""",
            (reservation_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Reservation not found.")
        balance = (Decimal(str(row["fare_amount"])) - Decimal(str(row["net_paid"]))).quantize(Decimal("0.01"))
        return {"reservation_id": row["reservation_id"], "ticket_no": row["ticket_no"],
                "fare_amount": row["fare_amount"], "net_paid": row["net_paid"],
                "balance_due": str(balance)}


@logged_operation
def revenue_report(start_date, end_date):
    if end_date < start_date:
        raise ValueError("End date must be on or after start date.")
    with _connect() as conn:
        rows = conn.execute(
            """SELECT o.port_name AS origin, d.port_name AS destination,
                      ROUND(SUM(CASE p.payment_type WHEN 'Payment' THEN p.amount
                                                   ELSE -p.amount END), 2) AS net_revenue
               FROM payment p JOIN reservation r ON r.reservation_id = p.reservation_id
               JOIN trip t ON t.trip_id = r.trip_id JOIN route rt ON rt.route_id = t.route_id
               JOIN port o ON o.port_id = rt.origin_port_id
               JOIN port d ON d.port_id = rt.destination_port_id
               WHERE date(p.paid_at) BETWEEN date(?) AND date(?)
               GROUP BY o.port_name, d.port_name ORDER BY net_revenue DESC""",
            (start_date, end_date),
        ).fetchall()
        return [dict(row) for row in rows]


def show(result):
    if isinstance(result, dict):
        print("-" * 58)
        for key, value in result.items():
            print(f"{key.replace('_', ' ').title()}: {value}")
        print("-" * 58)
    elif isinstance(result, list):
        if not result:
            print("No results found.")
        for row in result:
            show(row)
    else:
        print(result)


def main():
    print("\nINTER-ISLAND FERRY RESERVATION SYSTEM")
    print("=" * 42)
    try:
        with _connect() as conn:
            conn.execute("SELECT 1")
        print(f"Connected to: {DB_PATH.name}")
    except (sqlite3.Error, FileNotFoundError) as error:
        print(f"Database connection failed: {error}")
        return

    while True:
        print("""
1. Register passenger
2. Search passengers
3. Update passenger contact details
4. View scheduled trips
5. Add reservation
6. Search reservations
7. Check in passenger / mark no-show
8. Cancel reservation
9. Record payment
10. View reservation balance
11. Route revenue report
0. Exit
""")
        choice = input("Choose an option: ").strip()
        try:
            if choice == "0":
                print("Goodbye.")
                break
            elif choice == "1":
                passenger_id = create_passenger(
                    input("First name: ").strip(), input("Last name: ").strip(),
                    input("Date of birth (YYYY-MM-DD): ").strip(),
                    input("ID document type (Passport/National ID/Driver Licence): ").strip(),
                    input("ID document number: ").strip(),
                    input("Phone (optional): ").strip() or None,
                    input("Email (optional): ").strip() or None,
                )
                print(f"Passenger registered. Passenger ID: {passenger_id}")
            elif choice == "2":
                show(search_passengers(input("Search name, email or phone: ")))
            elif choice == "3":
                update_passenger_contact(
                    int(input("Passenger ID: ")),
                    input("New phone (blank if none): ").strip() or None,
                    input("New email (blank if none): ").strip() or None,
                )
                print("Passenger contact details updated.")
            elif choice == "4":
                show(list_scheduled_trips())
            elif choice == "5":
                show(add_reservation(
                    int(input("Trip ID: ")), int(input("Passenger ID: ")),
                    input("Fare category (Adult/Child/Senior): ").strip(),
                ))
            elif choice == "6":
                show(search_reservations(input("Ticket number or passenger name: ")))
            elif choice == "7":
                show(update_reservation(
                    input("Ticket number: "),
                    input("New status (Checked-in/No-show): ").strip(),
                ))
            elif choice == "8":
                show(cancel_reservation(
                    input("Ticket number: ").strip(),
                    input("Refund amount (0 if no refund): ").strip() or "0",
                    input("Refund method (Cash/Card/Bank transfer/Mobile): ").strip() or "Cash",
                ))
            elif choice == "9":
                show(record_payment(
                    int(input("Reservation ID: ")), input("Payment amount: "),
                    input("Method (Cash/Card/Bank transfer/Mobile): ").strip(),
                ))
            elif choice == "10":
                show(reservation_balance(int(input("Reservation ID: "))))
            elif choice == "11":
                show(revenue_report(
                    input("Start date (YYYY-MM-DD): ").strip(),
                    input("End date (YYYY-MM-DD): ").strip(),
                ))
            else:
                print("Choose a valid menu number.")
        except (ValueError, sqlite3.Error, FileNotFoundError) as error:
            print(f"Could not complete operation: {error}")


if __name__ == "__main__":
    main()
