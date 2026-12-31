"""Role-based command-line terminal for the Inter-Island Ferry Reservation system."""
from getpass import getpass
try:
    from . import ferry_app
except ImportError:
    import ferry_app

def _passengers():
    rows=ferry_app.search_passengers(input("Search name, email or phone: ").strip())
    for r in rows: print(f'{r["passenger_id"]}: {r["first_name"]} {r["last_name"]} | {r["phone"] or "no phone"} | {r["email"] or "no email"}')
    if not rows: print("No matching passengers.")
def _create():
    i=ferry_app.create_passenger(input("First name: ").strip(),input("Last name: ").strip(),input("DOB (YYYY-MM-DD): ").strip(),input("ID type (Passport, National ID, Driver Licence): ").strip(),input("ID number: ").strip(),input("Phone (optional): ").strip() or None,input("Email (optional): ").strip() or None)
    print(f"Passenger created: {i}")
def _contact():
    n=ferry_app.update_passenger_contact(int(input("Passenger ID: ")),input("Phone (blank to clear): ").strip() or None,input("Email (blank to clear): ").strip() or None)
    print("Updated." if n else "Passenger not found.")
def _trips():
    rows=ferry_app.list_scheduled_trips()
    for r in rows: print(f'#{r["trip_id"]} {r["origin"]} -> {r["destination"]} | {r["departure_time"]} | {r["vessel_name"]} | fare {r["base_fare"]} | seats {r["available_seats"]}')
    if not rows: print("No scheduled trips.")
def _book():
    r=ferry_app.add_reservation(int(input("Trip ID: ")),int(input("Passenger ID: ")),input("Category Adult/Child/Senior [Adult]: ").strip() or "Adult")
    print(f'Booking {r["ticket_no"]} created; reservation {r["reservation_id"]}; fare {r["fare_amount"]}.')
def _reservations():
    rows=ferry_app.search_reservations(input("Ticket number or passenger name: ").strip())
    for r in rows: print(f'{r["ticket_no"]} | {r["passenger_name"]} | {r["origin"]} -> {r["destination"]} | {r["departure_time"]} | {r["status"]} | {r["fare_amount"]}')
    if not rows: print("No matching reservations.")
def _status():
    print("Updated reservation:",ferry_app.update_reservation(input("Ticket: ").strip(),input("Status (Checked-in or No-show): ").strip()))
def _cancel():
    print("Cancelled reservation:",ferry_app.cancel_reservation(input("Ticket: ").strip(),input("Refund amount [0]: ").strip() or "0",input("Refund method [Cash]: ").strip() or "Cash"))
def _payment():
    print("Payment ID:",ferry_app.record_payment(int(input("Reservation ID: ")),input("Amount: ").strip(),input("Method (Cash, Card, Bank transfer, Mobile): ").strip()))
def _balance(): print(ferry_app.reservation_balance(int(input("Reservation ID: "))))
def _revenue():
    for r in ferry_app.revenue_report(input("Start date YYYY-MM-DD: ").strip(),input("End date YYYY-MM-DD: ").strip()):
        print(f'{r["route"]} | {r["payment_date"]} | net revenue {r["net_revenue"]}')
MENU={"1":("View scheduled trips",_trips),"2":("Search passengers",_passengers),"3":("Register passenger",_create),"4":("Update passenger contact",_contact),"5":("Create reservation",_book),"6":("Search reservations",_reservations),"7":("Check in / mark no-show",_status),"8":("Cancel reservation / refund",_cancel),"9":("Record payment",_payment),"10":("Reservation balance",_balance),"11":("Route revenue report",_revenue)}
ROLE_OPTIONS={"passenger":("1",),"agent":tuple(str(i) for i in range(1,11)),"captain":("1","7"),"admin":tuple(MENU)}
def main():
    print("Inter-Island Ferry Reservation — Supabase terminal")
    try: role=ferry_app.login(input("Email: ").strip(),getpass("Password: "))
    except Exception as e:
        print(f"Login failed ({type(e).__name__}): {e}"); print("Check Supabase Auth, assigned role and docs/application.log."); return
    print(f"Signed in as {role}. Operations/errors logged in docs/application.log.")
    try:
        while True:
            print("\nFerry menu")
            for k in ROLE_OPTIONS.get(role,()): print(f"{k}. {MENU[k][0]}")
            print("0. Exit"); choice=input("Choose: ").strip()
            if choice=="0": print("Goodbye."); return
            if choice not in ROLE_OPTIONS.get(role,()): print("Choose a listed option."); continue
            try: MENU[choice][1]()
            except (ValueError,TypeError) as e: print(f"Invalid input: {e}")
            except Exception as e: print(f"Operation failed ({type(e).__name__}). Check docs/application.log.")
    finally: ferry_app.logout()
if __name__=="__main__": main()
