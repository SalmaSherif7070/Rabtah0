"""Reproducible synthetic dataset generator.

Creates two independent groups of related CSV tables:

Group 1 (HR / project management):  employees, departments, projects, employee_projects
Group 2 (e-commerce):               customers, customer_addresses, products,
                                    product_categories, suppliers, orders,
                                    order_items, payments, shipments

The two groups share no foreign keys, so the schema graph must resolve them
into two separate connected components.

Run:
    python -m backend.app.data.generate_data
or import and call ``generate_all(output_dir)``.
"""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 42

# --------------------------------------------------------------------------- #
# Reference pools for realistic-looking values
# --------------------------------------------------------------------------- #
FIRST_NAMES = [
    "James", "Mary", "John", "Patricia", "Robert", "Jennifer", "Michael",
    "Linda", "William", "Elizabeth", "David", "Barbara", "Richard", "Susan",
    "Joseph", "Jessica", "Thomas", "Sarah", "Charles", "Karen", "Omar",
    "Fatima", "Youssef", "Layla", "Hassan", "Nour", "Ali", "Mona", "Khaled",
    "Rania",
]
LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez",
    "Wilson", "Anderson", "Hassan", "Ibrahim", "Mahmoud", "Said", "Farouk",
]
JOB_TITLES = [
    "Software Engineer", "Senior Software Engineer", "Data Analyst",
    "Product Manager", "QA Engineer", "DevOps Engineer", "UX Designer",
    "Engineering Manager", "Accountant", "HR Specialist", "Sales Executive",
    "Marketing Specialist",
]
DEPARTMENT_NAMES = [
    "Engineering", "Data & Analytics", "Product", "Human Resources",
    "Finance", "Sales", "Marketing", "Operations",
]
PROJECT_PREFIXES = [
    "Apollo", "Orion", "Titan", "Nebula", "Phoenix", "Atlas", "Vega",
    "Horizon", "Quantum", "Falcon", "Zephyr", "Catalyst",
]
PROJECT_SUFFIXES = ["Platform", "Migration", "Revamp", "Rollout", "Initiative", "Upgrade"]
PROJECT_ROLES = ["Developer", "Lead", "Reviewer", "Tester", "Architect", "Analyst"]

CITIES = [
    "Cairo", "Alexandria", "Giza", "New York", "London", "Berlin", "Dubai",
    "Riyadh", "Paris", "Madrid", "Toronto", "Sydney",
]
PRODUCT_CATEGORIES = ["Electronics", "Home", "Books", "Clothing", "Sports", "Toys"]
CATEGORY_DESCRIPTIONS = {
    "Electronics": "Consumer electronics, gadgets and accessories.",
    "Home": "Household, kitchen and homeware goods.",
    "Books": "Printed books, textbooks and reference titles.",
    "Clothing": "Apparel, footwear and fashion accessories.",
    "Sports": "Fitness gear and sporting equipment.",
    "Toys": "Games, puzzles and toys for all ages.",
}
SUPPLIER_NAMES = [
    "Globex", "Initech", "Umbrella Supplies", "Soylent Goods", "Acme Trading",
    "Stark Wholesale", "Wayne Distribution", "Wonka Imports",
]
SUPPLIER_COUNTRIES = ["USA", "Germany", "China", "UAE", "UK", "Egypt", "Turkey", "India"]
PAYMENT_METHODS = ["credit_card", "paypal", "bank_transfer", "cash_on_delivery", "apple_pay"]
PAYMENT_STATUSES = ["paid", "pending", "failed", "refunded"]
CARRIERS = ["DHL", "FedEx", "UPS", "Aramex", "USPS"]
SHIPMENT_STATUSES = ["preparing", "in_transit", "delivered", "returned"]
STREET_TYPES = ["St", "Ave", "Rd", "Blvd", "Lane"]
ADDRESS_COUNTRIES = ["Egypt", "USA", "UK", "Germany", "UAE", "France", "Canada", "Australia"]
PRODUCT_NOUNS = {
    "Electronics": ["Headphones", "Keyboard", "Monitor", "Webcam", "Router", "Speaker"],
    "Home": ["Lamp", "Kettle", "Blender", "Cushion", "Clock", "Mug"],
    "Books": ["Novel", "Cookbook", "Biography", "Textbook", "Journal"],
    "Clothing": ["T-Shirt", "Jacket", "Sneakers", "Cap", "Scarf"],
    "Sports": ["Yoga Mat", "Dumbbell", "Bottle", "Jump Rope", "Gloves"],
    "Toys": ["Puzzle", "Building Blocks", "Action Figure", "Board Game"],
}
PRODUCT_ADJ = ["Pro", "Max", "Lite", "Classic", "Eco", "Ultra", "Mini", "Plus"]
ORDER_STATUSES = ["pending", "processing", "shipped", "delivered", "cancelled"]
REGIONS = ["North", "South", "East", "West"]


def _d(base: date, days: int) -> str:
    return (base + timedelta(days=days)).isoformat()


# --------------------------------------------------------------------------- #
# Group 1 - HR / project management
# --------------------------------------------------------------------------- #
def _generate_group1(rng: random.Random) -> dict[str, list[dict]]:
    n_departments = 8
    n_employees = 40
    n_projects = 15

    # Departments first (manager_id filled in after employees exist -> circular ref)
    departments = []
    for i in range(1, n_departments + 1):
        departments.append(
            {
                "department_id": i,
                "department_name": DEPARTMENT_NAMES[i - 1],
                "manager_id": None,  # resolved later
                "budget": rng.randint(120000, 900000),
            }
        )

    # Employees
    employees = []
    base_hire = date(2018, 1, 1)
    for i in range(1, n_employees + 1):
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        dept_id = rng.randint(1, n_departments)
        # A few employees have a NULL department (not yet assigned)
        if rng.random() < 0.08:
            dept_id = None
        salary = rng.choice([None]) if rng.random() < 0.05 else rng.randint(9000, 65000)
        employees.append(
            {
                "employee_id": i,
                "employee_name": name,
                "department_id": dept_id,
                "job_title": rng.choice(JOB_TITLES),
                "salary": salary,
                "hire_date": _d(base_hire, rng.randint(0, 2500)),
            }
        )

    # Assign a manager to each department from employees in that department (optional)
    for dept in departments:
        candidates = [
            e["employee_id"]
            for e in employees
            if e["department_id"] == dept["department_id"]
        ]
        if candidates and rng.random() < 0.85:  # some departments have no manager (NULL)
            dept["manager_id"] = rng.choice(candidates)

    # Projects
    projects = []
    base_start = date(2021, 1, 1)
    for i in range(1, n_projects + 1):
        start_offset = rng.randint(0, 900)
        duration = rng.randint(60, 540)
        name = f"{rng.choice(PROJECT_PREFIXES)} {rng.choice(PROJECT_SUFFIXES)}"
        # Some projects are ongoing -> NULL end_date
        end_date = None if rng.random() < 0.3 else _d(base_start, start_offset + duration)
        projects.append(
            {
                "project_id": i,
                "project_name": name,
                "department_id": rng.randint(1, n_departments),
                "budget": rng.choice([None]) if rng.random() < 0.05 else rng.randint(20000, 500000),
                "start_date": _d(base_start, start_offset),
                "end_date": end_date,
            }
        )

    # Employee-project assignments (many-to-many).
    # Deliberately leave some employees unassigned.
    employee_projects = []
    assignable = [e["employee_id"] for e in employees]
    # Ensure a subset stays unassigned: only ~75% of employees get projects
    rng.shuffle(assignable)
    assigned_pool = assignable[: int(len(assignable) * 0.75)]
    seen: set[tuple[int, int]] = set()
    for emp_id in assigned_pool:
        n_assign = rng.randint(1, 3)
        chosen_projects = rng.sample(range(1, n_projects + 1), k=min(n_assign, n_projects))
        for proj_id in chosen_projects:
            key = (emp_id, proj_id)
            if key in seen:
                continue
            seen.add(key)
            employee_projects.append(
                {
                    "employee_id": emp_id,
                    "project_id": proj_id,
                    "role": rng.choice(PROJECT_ROLES),
                    "allocation_percentage": rng.choice([10, 20, 25, 40, 50, 75, 100]),
                }
            )

    return {
        "departments": departments,
        "employees": employees,
        "projects": projects,
        "employee_projects": employee_projects,
    }


# --------------------------------------------------------------------------- #
# Group 2 - e-commerce
# --------------------------------------------------------------------------- #
def _generate_group2(rng: random.Random) -> dict[str, list[dict]]:
    n_customers = 30
    n_products = 25
    n_orders = 120

    # Product categories (normalized reference table for products.category_id).
    product_categories = []
    for i, cat in enumerate(PRODUCT_CATEGORIES, start=1):
        product_categories.append(
            {
                "category_id": i,
                "category_name": cat,
                "description": CATEGORY_DESCRIPTIONS[cat],
            }
        )
    category_id_by_name = {c["category_name"]: c["category_id"] for c in product_categories}

    # Suppliers (referenced by products.supplier_id).
    suppliers = []
    n_suppliers = len(SUPPLIER_NAMES)
    for i in range(1, n_suppliers + 1):
        nm = SUPPLIER_NAMES[i - 1]
        suppliers.append(
            {
                "supplier_id": i,
                "supplier_name": nm,
                "country": SUPPLIER_COUNTRIES[(i - 1) % len(SUPPLIER_COUNTRIES)],
                "contact_email": nm.lower().replace(" ", "") + "@supplier.com",
            }
        )

    # Customers
    customers = []
    base_reg = date(2020, 1, 1)
    for i in range(1, n_customers + 1):
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        email = name.lower().replace(" ", ".") + f"{i}@example.com"
        city = None if rng.random() < 0.07 else rng.choice(CITIES)
        customers.append(
            {
                "customer_id": i,
                "customer_name": name,
                "email": email,
                "city": city,
                "registration_date": _d(base_reg, rng.randint(0, 1800)),
            }
        )

    # Customer addresses (1-2 per customer; the first is the default).
    customer_addresses = []
    addr_id = 1
    for c in customers:
        for k in range(rng.choice([1, 1, 2])):
            customer_addresses.append(
                {
                    "address_id": addr_id,
                    "customer_id": c["customer_id"],
                    "address_line": f"{rng.randint(1, 300)} {rng.choice(PROJECT_PREFIXES)} {rng.choice(STREET_TYPES)}",
                    "city": rng.choice(CITIES),
                    "country": rng.choice(ADDRESS_COUNTRIES),
                    "postal_code": f"{rng.randint(10000, 99999)}",
                    "is_default": 1 if k == 0 else 0,
                }
            )
            addr_id += 1

    # Products (normalized: category_id + supplier_id FKs replace free-text category)
    products = []
    for i in range(1, n_products + 1):
        category = rng.choice(PRODUCT_CATEGORIES)
        noun = rng.choice(PRODUCT_NOUNS[category])
        name = f"{noun} {rng.choice(PRODUCT_ADJ)}"
        products.append(
            {
                "product_id": i,
                "product_name": name,
                "category_id": category_id_by_name[category],
                "supplier_id": rng.randint(1, n_suppliers),
                "price": round(rng.uniform(5, 800), 2),
                "stock_quantity": rng.choice([None]) if rng.random() < 0.05 else rng.randint(0, 500),
            }
        )

    # Orders - ensure some customers have multiple orders.
    # Dates span 2023-01-01 .. 2024-12 so monthly trends and 2024 filters work.
    orders = []
    base_order = date(2023, 1, 1)
    # Give the first few customers several orders deliberately
    customer_pick = (
        [1, 1, 1, 2, 2, 3, 3]
        + [rng.randint(1, n_customers) for _ in range(n_orders - 7)]
    )
    for i in range(1, n_orders + 1):
        customers_for_order = customer_pick[i - 1]
        orders.append(
            {
                "order_id": i,
                "customer_id": customers_for_order,
                "order_date": _d(base_order, rng.randint(0, 729)),
                "order_status": rng.choice(ORDER_STATUSES),
                "region": rng.choice(REGIONS),
            }
        )

    # Order items - each order has 1..4 products
    order_items = []
    item_id = 1
    product_price = {p["product_id"]: p["price"] for p in products}
    order_total: dict[int, float] = {}
    for order in orders:
        n_items = rng.randint(1, 4)
        chosen = rng.sample(range(1, n_products + 1), k=min(n_items, n_products))
        for prod_id in chosen:
            qty = rng.randint(1, 5)
            order_total[order["order_id"]] = (
                order_total.get(order["order_id"], 0.0) + qty * product_price[prod_id]
            )
            order_items.append(
                {
                    "order_item_id": item_id,
                    "order_id": order["order_id"],
                    "product_id": prod_id,
                    "quantity": qty,
                    "unit_price": product_price[prod_id],
                }
            )
            item_id += 1

    # Payments - one per order; status tracks the order's lifecycle.
    payments = []
    pay_id = 1
    for order in orders:
        status = order["order_status"]
        if status == "cancelled":
            pstatus = rng.choice(["refunded", "failed"])
        elif status in ("pending", "processing"):
            pstatus = rng.choice(["pending", "paid"])
        else:  # shipped / delivered
            pstatus = "paid"
        od = date.fromisoformat(order["order_date"])
        payments.append(
            {
                "payment_id": pay_id,
                "order_id": order["order_id"],
                "payment_method": rng.choice(PAYMENT_METHODS),
                "amount": round(order_total.get(order["order_id"], 0.0), 2),
                "payment_status": pstatus,
                "payment_date": _d(od, rng.randint(0, 2)),
            }
        )
        pay_id += 1

    # Shipments - only for orders that have left the warehouse.
    shipments = []
    ship_id = 1
    for order in orders:
        if order["order_status"] not in ("shipped", "delivered"):
            continue
        carrier = rng.choice(CARRIERS)
        od = date.fromisoformat(order["order_date"])
        shipped = _d(od, rng.randint(1, 4))
        if order["order_status"] == "delivered":
            sstatus = "delivered"
            delivered = _d(date.fromisoformat(shipped), rng.randint(2, 10))
        else:
            sstatus = rng.choice(["preparing", "in_transit"])
            delivered = None
        shipments.append(
            {
                "shipment_id": ship_id,
                "order_id": order["order_id"],
                "carrier": carrier,
                "tracking_number": f"{carrier[:2].upper()}{rng.randint(10**9, 10**10 - 1)}",
                "shipped_date": shipped,
                "delivered_date": delivered,
                "shipment_status": sstatus,
            }
        )
        ship_id += 1

    return {
        "customers": customers,
        "customer_addresses": customer_addresses,
        "product_categories": product_categories,
        "suppliers": suppliers,
        "products": products,
        "orders": orders,
        "order_items": order_items,
        "payments": payments,
        "shipments": shipments,
    }


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #
def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        raise ValueError(f"No rows to write for {path}")
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if v is None else v) for k, v in row.items()})


def generate_all(output_dir: str | Path) -> dict[str, int]:
    """Generate every CSV file into ``output_dir``. Returns {table: row_count}."""
    rng = random.Random(SEED)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    tables: dict[str, list[dict]] = {}
    tables.update(_generate_group1(rng))
    tables.update(_generate_group2(rng))

    counts = {}
    for name, rows in tables.items():
        _write_csv(out / f"{name}.csv", rows)
        counts[name] = len(rows)
    return counts


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[3] / "data_csv"
    result = generate_all(target)
    print(f"Generated CSVs in: {target}")
    for name, count in result.items():
        print(f"  {name:20s} {count:4d} rows")
