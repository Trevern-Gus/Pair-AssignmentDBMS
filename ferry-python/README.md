# Ferry Python interface

Run from the project root in PowerShell after installing the requirements.

```powershell
& ".\.venv\Scripts\python.exe" -m pip install -r ".\ferry-python\requirements.txt"
& ".\.venv\Scripts\python.exe" ".\ferry-python\ferry_app.py"
```

The default connection is localhost, database ferry_test, user postgres.
Enter the database password when prompted. Use --database, --user and --host
to select a different connection.

The menu adds a reservation, searches tickets or passenger names, updates a
confirmed booking to Checked-in or No-show, and reports net route payments
for an inclusive date range. Use the test database for changes.

Child and Senior fares use 50% and 75% of the route base fare respectively.
The database trigger checks capacity on booking. Booking requires an existing
passenger and a scheduled trip. Payments and cancellation are handled separately
by the database scripts at present.
