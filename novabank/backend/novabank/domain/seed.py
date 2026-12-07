"""Demo data (kept in the domain layer so adapters without a database can reuse it)."""

DEMO_PASSWORD = "Pass@1234"  # noqa: S105  (public demo credential)
SEED_CUSTOMERS = [
    (1001, "Aarav Sharma", "aarav.sharma@example.com", "Savings", 12500.00),
    (1002, "Priya Patel", "priya.patel@example.com", "Checking", 8200.50),
    (1003, "Rohan Mehta", "rohan.mehta@example.com", "Savings", 15750.75),
    (1004, "Ananya Iyer", "ananya.iyer@example.com", "Checking", 4300.00),
    (1005, "Vikram Singh", "vikram.singh@example.com", "Savings", 22000.00),
    (1006, "Neha Gupta", "neha.gupta@example.com", "Checking", 9100.25),
    (1007, "Kabir Khan", "kabir.khan@example.com", "Savings", 6800.00),
    (1008, "Sara Thomas", "sara.thomas@example.com", "Checking", 11250.00),
    (1009, "Arjun Reddy", "arjun.reddy@example.com", "Savings", 3050.40),
    (1010, "Meera Nair", "meera.nair@example.com", "Checking", 18900.00),
]
