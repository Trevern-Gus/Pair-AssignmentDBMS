"""PostgreSQL/Supabase application logic for the Inter-Island Ferry Reservation System."""
import logging, os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from pathlib import Path
from uuid import uuid4
from dotenv import load_dotenv
from supabase import create_client

ROOT=Path(__file__).resolve().parent
load_dotenv(ROOT/".env")
LOG_PATH=ROOT/"docs"/"application.log"
LOG_PATH.parent.mkdir(parents=True,exist_ok=True)
logger=logging.getLogger("ferry.postgres")
logger.setLevel(logging.INFO); logger.propagate=False
if not logger.handlers:
    h=logging.FileHandler(LOG_PATH,encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s")); logger.addHandler(h)
_client=None
_role=None

def logged_operation(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        logger.info("operation_start name=%s",fn.__name__)
        try: result=fn(*a,**kw)
        except Exception as e:
            logger.exception("operation_failed name=%s error_type=%s",fn.__name__,type(e).__name__); raise
        logger.info("operation_complete name=%s %s",fn.__name__,f"rows={len(result)}" if isinstance(result,list) else "completed")
        return result
    return wrapped

def _new_client():
    url,key=os.getenv("SUPABASE_URL"),os.getenv("SUPABASE_ANON_KEY")
    if not url or not key: raise RuntimeError("Set SUPABASE_URL and SUPABASE_ANON_KEY in .env.")
    return create_client(url,key)
def _db():
    if _client is None: raise RuntimeError("Please sign in first.")
    return _client.schema("ferry")
def require_role(roles):
    if _role not in roles: raise PermissionError("Your account role is not permitted to perform this operation.")

@logged_operation
def login(email,password):
    global _client,_role
    c=_new_client(); auth=c.auth.sign_in_with_password({"email":email,"password":password})
    if not auth.session: raise PermissionError("Supabase did not create a login session.")
    _client=c
    row=c.schema("ferry").table("app_user_role").select("role").eq("user_id",auth.user.id).maybe_single().execute().data
    if not row:
        c.auth.sign_out(); _client=None
        raise PermissionError("No ferry role is assigned to this Supabase account.")
    _role=row["role"]; return _role
def logout():
    global _client,_role
    if _client:
        try: _client.auth.sign_out()
        finally: _client=None; _role=None
def get_role(): return _role

@logged_operation
def check_connection():
    import psycopg
    from psycopg.rows import dict_row
    url=os.getenv("DATABASE_URL")
    if not url: raise RuntimeError("Set DATABASE_URL to the private Supabase PostgreSQL connection string.")
    with psycopg.connect(url,sslmode="require",row_factory=dict_row) as conn:
        return conn.execute("SELECT current_database() AS database_name,current_user AS database_role,current_setting('server_version') AS server_version").fetchone()

@logged_operation
def create_passenger(first_name,last_name,date_of_birth,id_doc_type,id_doc_no,phone=None,email=None):
    require_role({"agent","admin"})
    r=_db().table("passenger").insert({"first_name":first_name.strip(),"last_name":last_name.strip(),"date_of_birth":date_of_birth,"id_doc_type":id_doc_type,"id_doc_no":id_doc_no.strip(),"phone":phone or None,"email":email or None}).select("passenger_id").execute()
    return r.data[0]["passenger_id"]
@logged_operation
def search_passengers(term):
    require_role({"agent","admin"}); c=_db(); fields="passenger_id,first_name,last_name,phone,email"; found={}
    for col in ("first_name","last_name","email","phone"):
        for row in c.table("passenger").select(fields).ilike(col,f"%{term}%").limit(50).execute().data: found[row["passenger_id"]]=row
    return sorted(found.values(),key=lambda x:((x["last_name"] or "").lower(),(x["first_name"] or "").lower()))
@logged_operation
def update_passenger_contact(passenger_id,phone,email):
    require_role({"agent","admin"})
    return len(_db().table("passenger").update({"phone":phone or None,"email":email or None}).eq("passenger_id",passenger_id).select("passenger_id").execute().data)
@logged_operation
def list_scheduled_trips():
    require_role({"passenger","agent","captain","admin"})
    return _db().rpc("list_scheduled_trips").execute().data
@logged_operation
def add_reservation(trip_id,passenger_id,category="Adult"):
    require_role({"agent","admin"})
    factor={"Adult":Decimal("1"),"Child":Decimal(".50"),"Senior":Decimal(".75")}
    if category not in factor: raise ValueError("Category must be Adult, Child or Senior.")
    c=_db()
    trip=c.table("trip").select("route_id,status").eq("trip_id",trip_id).single().execute().data
    if trip["status"]!="Scheduled": raise ValueError("Only scheduled trips can be booked.")
    route=c.table("route").select("base_fare,status").eq("route_id",trip["route_id"]).single().execute().data
    if route["status"]!="Active": raise ValueError("Route is not active.")
    fare=(Decimal(str(route["base_fare"]))*factor[category]).quantize(Decimal(".01"))
    r=c.table("reservation").insert({"trip_id":trip_id,"passenger_id":passenger_id,"fare_category":category,"fare_amount":str(fare),"status":"Confirmed"}).select("reservation_id,ticket_no,fare_amount").execute()
    return r.data[0]
@logged_operation
def search_reservations(term):
    require_role({"agent","admin"})
    return _db().table("vw_reservation_details").select("*").or_(f"ticket_no.ilike.%{term}%,passenger_name.ilike.%{term}%").limit(50).execute().data
@logged_operation
def update_reservation(ticket_no,new_status):
    require_role({"agent","admin","captain"})
    if new_status not in {"Checked-in","No-show"}: raise ValueError("Status must be Checked-in or No-show.")
    rows=_db().table("reservation").update({"status":new_status}).eq("ticket_no",ticket_no).eq("status","Confirmed").select("reservation_id").execute().data
    if not rows: raise ValueError("Ticket not found or not Confirmed.")
    return rows[0]["reservation_id"]
@logged_operation
def cancel_reservation(ticket_no,refund_amount=0,method="Cash"):
    require_role({"agent","admin"})
    amount=Decimal(str(refund_amount)).quantize(Decimal(".01"))
    if amount<0: raise ValueError("Refund cannot be negative.")
    c=_db(); b=c.table("reservation").select("reservation_id,status,fare_amount").eq("ticket_no",ticket_no).single().execute().data
    if b["status"]!="Confirmed": raise ValueError("Only Confirmed reservations can be cancelled.")
    if amount>Decimal(str(b["fare_amount"])): raise ValueError("Refund cannot exceed fare.")
    c.table("reservation").update({"status":"Cancelled","cancelled_at":datetime.now(timezone.utc).isoformat(),"refund_amount":str(amount)}).eq("reservation_id",b["reservation_id"]).execute()
    if amount>0:
        c.table("payment").insert({"reservation_id":b["reservation_id"],"amount":str(amount),"payment_type":"Refund","method":method,"reference_no":"REF-"+uuid4().hex[:12].upper()}).execute()
    return b["reservation_id"]
@logged_operation
def record_payment(reservation_id,amount,method):
    require_role({"agent","admin"})
    try: amount=Decimal(str(amount)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
    except (InvalidOperation,ValueError): raise ValueError("Enter a valid amount.")
    if amount<=0: raise ValueError("Amount must be greater than zero.")
    r=_db().table("payment").insert({"reservation_id":reservation_id,"amount":str(amount),"payment_type":"Payment","method":method,"reference_no":"PAY-"+uuid4().hex[:12].upper()}).select("payment_id").execute()
    return r.data[0]["payment_id"]
@logged_operation
def reservation_balance(reservation_id):
    require_role({"agent","admin"})
    return _db().rpc("get_reservation_balance",{"p_reservation_id":reservation_id}).execute().data
@logged_operation
def revenue_report(start_date,end_date):
    require_role({"admin"})
    if end_date<start_date: raise ValueError("End date must not be earlier than start date.")
    return _db().rpc("route_revenue_report",{"p_start_date":start_date,"p_end_date":end_date}).execute().data
