"""Seed demo chats + fake datasource connections on startup (idempotent).

Owned by the built-in ``admin@local`` user so a fresh install shows a populated
history and connections list for demos. Controlled by ``settings.SEED_DEMO``.

Chat messages are static canned Q&A (no LLM / Neo4j required) so the demo works
fully offline. The one real connection is a SQLite file built in the stable
``storage/datasources`` dir - never a temp folder - and any stray ``ext.db``
left behind by earlier ad-hoc runs is cleaned up on startup.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
from pathlib import Path

from .config import settings
from .db.base import SessionLocal
from .db.models import Chat, Datasource, Message, User

logger = logging.getLogger("demo.seed")

# ---------------------------------------------------------------------------
# Fake connections (admin-owned). Only the SQLite one points at a real file;
# the rest are realistic-looking configs left in the "new" (untested) state.
# ---------------------------------------------------------------------------
def _sqlite_path() -> Path:
    return settings.DATASOURCE_DIR / "ext.db"


_FAKE_SOURCES = [
    (
        "Production Postgres",
        "postgres",
        {"host": "db.internal.acme.co", "port": 5432, "database": "sales",
         "user": "readonly", "password": "demo-secret"},
        "new",
    ),
    (
        "Analytics MySQL",
        "mysql",
        {"host": "mysql.analytics.acme.co", "port": 3306, "database": "warehouse",
         "user": "analyst", "password": "demo-secret"},
        "new",
    ),
    (
        "Events ClickHouse",
        "clickhouse",
        {"host": "clickhouse.acme.co", "port": 8443, "database": "events",
         "user": "default", "password": "demo-secret"},
        "new",
    ),
    (
        "Sample SQLite",
        "sqlite",
        {"path": str(_sqlite_path())},
        "ready",
    ),
]


def _build_sqlite_file() -> None:
    """Create a rich, real SQLite file so every chart type can be demonstrated.

    Schema: departments, employees (with hire dates → line), products (3
    categories), orders (12 months, 4 regions → line/pie/pieofpie), projects and
    employee_projects (many-to-many → aggregate joins). Rebuilt automatically if
    an older thin version (no ``orders`` table) is found.
    """
    import random

    path = _sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            ro = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            has_orders = ro.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='orders'"
            ).fetchone()
            ro.close()
            if has_orders:
                return  # already the rich schema
        except sqlite3.Error:
            pass
        path.unlink(missing_ok=True)  # replace stale/thin file

    departments = [
        (1, "Engineering", 420000), (2, "Sales", 275000), (3, "Marketing", 180000),
        (4, "Support", 140000), (5, "Finance", 160000), (6, "Research", 240000),
    ]
    # (id, name, salary, department_id, hire_date, role)
    employees = [
        (1, "Ava Chen", 32000, 1, "2019-03-14", "Engineer"),
        (2, "Liam Patel", 28500, 1, "2020-07-01", "Engineer"),
        (3, "Noah Kim", 19000, 2, "2021-02-20", "Sales Rep"),
        (4, "Mia Rossi", 24500, 3, "2019-11-05", "Marketer"),
        (5, "Emma Davis", 41000, 1, "2018-05-19", "Senior Engineer"),
        (6, "Oliver Smith", 23000, 2, "2022-01-10", "Sales Rep"),
        (7, "Sophia Lee", 26500, 3, "2020-09-12", "Content Lead"),
        (8, "Lucas Brown", 30000, 6, "2021-06-30", "Researcher"),
        (9, "Isabella Garcia", 21000, 4, "2022-03-15", "Support Agent"),
        (10, "Mason Wilson", 48000, 5, "2017-08-22", "Finance Lead"),
        (11, "Amelia Martinez", 27000, 6, "2020-04-18", "Researcher"),
        (12, "Ethan Anderson", 22500, 4, "2021-10-02", "Support Agent"),
        (13, "Harper Thomas", 35000, 1, "2019-01-25", "Engineer"),
        (14, "James Taylor", 25500, 2, "2022-05-11", "Sales Rep"),
        (15, "Evelyn Moore", 29500, 3, "2018-12-03", "Marketer"),
        (16, "Benjamin Jackson", 52000, 5, "2016-07-14", "CFO"),
        (17, "Charlotte White", 31000, 6, "2021-09-19", "Researcher"),
        (18, "Henry Harris", 20000, 4, "2023-01-08", "Support Agent"),
        (19, "Ella Clark", 37000, 1, "2020-02-28", "Engineer"),
        (20, "Alexander Lewis", 24000, 2, "2019-06-17", "Sales Rep"),
        (21, "Grace Walker", 28000, 3, "2022-08-23", "Marketer"),
        (22, "Daniel Hall", 45000, 5, "2018-03-30", "Analyst"),
        (23, "Chloe Young", 33000, 6, "2020-11-09", "Researcher"),
        (24, "Michael King", 26000, 4, "2021-04-26", "Support Lead"),
    ]
    # (id, name, category, unit_price)
    products = [
        (1, "Pro Plan", "Software", 99), (2, "Team Plan", "Software", 59),
        (3, "Starter Plan", "Software", 19), (4, "Add-on Seats", "Software", 9),
        (5, "Enterprise Suite", "Software", 299), (6, "Analytics Module", "Software", 79),
        (7, "API Gateway", "Service", 149), (8, "Priority Support", "Service", 199),
        (9, "On-Prem License", "Service", 2000), (10, "Data Connector", "Service", 39),
        (11, "USB Security Key", "Hardware", 45), (12, "Edge Appliance", "Hardware", 1200),
    ]
    projects = [
        (1, "Graph Platform", 1), (2, "Billing Revamp", 5), (3, "Campaign 2024", 3),
        (4, "Support Portal", 4), (5, "ML Pipeline", 6),
    ]
    employee_projects = [
        (1, 1, "Lead"), (2, 1, "Developer"), (5, 1, "Architect"), (13, 1, "Developer"),
        (19, 1, "Developer"), (10, 2, "Owner"), (16, 2, "Sponsor"), (22, 2, "Analyst"),
        (4, 3, "Lead"), (7, 3, "Creative"), (15, 3, "Strategist"), (21, 3, "Coordinator"),
        (9, 4, "Agent"), (12, 4, "Agent"), (18, 4, "Agent"), (24, 4, "Lead"), (2, 4, "Developer"),
        (8, 5, "Lead"), (11, 5, "Researcher"), (17, 5, "Researcher"), (23, 5, "Researcher"),
        (5, 5, "Advisor"),
    ]
    # Deterministic orders across 12 months of 2024 and 4 regions.
    price = {p[0]: p[3] for p in products}
    regions = ["North", "South", "East", "West"]
    rng = random.Random(42)
    orders = []
    for oid in range(1, 91):
        pid = rng.randint(1, 12)
        month = rng.randint(1, 12)
        qty = rng.randint(1, 20)
        orders.append((oid, pid, f"2024-{month:02d}", price[pid] * qty, rng.choice(regions)))

    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE departments (
                department_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                budget INTEGER NOT NULL
            );
            CREATE TABLE employees (
                employee_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                salary INTEGER NOT NULL,
                department_id INTEGER REFERENCES departments(department_id),
                hire_date TEXT NOT NULL,
                role TEXT NOT NULL
            );
            CREATE TABLE products (
                product_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                unit_price INTEGER NOT NULL
            );
            CREATE TABLE orders (
                order_id INTEGER PRIMARY KEY,
                product_id INTEGER REFERENCES products(product_id),
                order_month TEXT NOT NULL,
                amount INTEGER NOT NULL,
                region TEXT NOT NULL
            );
            CREATE TABLE projects (
                project_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                department_id INTEGER REFERENCES departments(department_id)
            );
            CREATE TABLE employee_projects (
                employee_id INTEGER REFERENCES employees(employee_id),
                project_id INTEGER REFERENCES projects(project_id),
                role TEXT NOT NULL,
                PRIMARY KEY (employee_id, project_id)
            );
            """
        )
        conn.executemany("INSERT INTO departments VALUES (?,?,?)", departments)
        conn.executemany("INSERT INTO employees VALUES (?,?,?,?,?,?)", employees)
        conn.executemany("INSERT INTO products VALUES (?,?,?,?)", products)
        conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?)", orders)
        conn.executemany("INSERT INTO projects VALUES (?,?,?)", projects)
        conn.executemany("INSERT INTO employee_projects VALUES (?,?,?)", employee_projects)
        conn.commit()
    finally:
        conn.close()
    logger.info("Built rich demo SQLite file at %s", path)


def _cleanup_orphan_ext_db() -> None:
    """Remove stray ext.db files left in the system temp dir by earlier runs.

    Earlier ad-hoc seeding dropped ext.db into a Temp\\claude\\tmp_*/ folder and
    never cleaned it up. Target only those temp build dirs so nothing real is
    touched; the canonical copy lives under storage/datasources.
    """
    claude_tmp = Path(tempfile.gettempdir()) / "claude"
    if not claude_tmp.is_dir():
        return
    removed = 0
    for stray in claude_tmp.glob("tmp*/ext.db"):
        try:
            stray.unlink()
            removed += 1
            # Drop the temp build dir too if it's now empty.
            try:
                next(stray.parent.iterdir())
            except StopIteration:
                stray.parent.rmdir()
        except OSError as exc:  # pragma: no cover - best effort cleanup
            logger.warning("Could not remove stray %s: %s", stray, exc)
    if removed:
        logger.info("Cleaned up %d orphaned temp ext.db file(s).", removed)


# ---------------------------------------------------------------------------
# Canned demo chats. Each is (title, [(question, assistant_result), ...]).
# assistant_result matches the shape the frontend <Message> expects.
# ---------------------------------------------------------------------------
def _answered(answer, sql, columns, rows, chart=None, selected=None):
    return {
        "status": "answered",
        "answer": answer,
        "sql": sql,
        "columns": columns,
        "rows": rows,
        "chart": chart or {"type": "none"},
        "truncated": False,
        "trace": {"selected_tables": selected or []},
    }


_DEMO_CHATS = [
    (
        "Budget by department",
        [
            (
                "What is the total budget allocated to each department?",
                _answered(
                    "Engineering has the largest budget at $420,000, followed by Sales "
                    "($275,000) and Marketing ($180,000).",
                    "SELECT name, budget FROM departments ORDER BY budget DESC;",
                    ["name", "budget"],
                    [["Engineering", 420000], ["Sales", 275000], ["Marketing", 180000]],
                    {"type": "partitionedbar", "category_field": "name",
                     "value_fields": ["budget"], "title": "Budget by department"},
                    ["departments"],
                ),
            ),
        ],
    ),
    (
        "Top-selling products",
        [
            (
                "What are the top-selling products based on total sales?",
                _answered(
                    "The Pro Plan leads with $84,200 in total sales, ahead of the Team "
                    "Plan ($61,500) and Starter Plan ($38,900).",
                    "SELECT product, SUM(amount) AS total_sales FROM orders "
                    "GROUP BY product ORDER BY total_sales DESC LIMIT 5;",
                    ["product", "total_sales"],
                    [["Pro Plan", 84200], ["Team Plan", 61500],
                     ["Starter Plan", 38900], ["Add-on Seats", 12400]],
                    {"type": "partitionedbar", "category_field": "product",
                     "value_fields": ["total_sales"], "title": "Top sellers"},
                    ["orders"],
                ),
            ),
        ],
    ),
    (
        "High earners",
        [
            (
                "Show me all employees earning more than 20,000.",
                _answered(
                    "Three employees earn over 20,000: Ava Chen ($32,000), Liam Patel "
                    "($28,500) and Mia Rossi ($24,500).",
                    "SELECT name, salary FROM employees WHERE salary > 20000 "
                    "ORDER BY salary DESC;",
                    ["name", "salary"],
                    [["Ava Chen", 32000], ["Liam Patel", 28500], ["Mia Rossi", 24500]],
                    {"type": "partitionedbar", "category_field": "name",
                     "value_fields": ["salary"], "title": "Employees earning > 20,000"},
                    ["employees"],
                ),
            ),
            (
                "Which department does the top earner belong to?",
                _answered(
                    "Ava Chen, the top earner at $32,000, works in the Engineering department.",
                    "SELECT e.name, d.name AS department FROM employees e "
                    "JOIN departments d ON e.department_id = d.department_id "
                    "ORDER BY e.salary DESC LIMIT 1;",
                    ["name", "department"],
                    [["Ava Chen", "Engineering"]],
                    None,
                    ["employees", "departments"],
                ),
            ),
        ],
    ),
]


def seed_demo() -> None:
    if not settings.SEED_DEMO:
        return

    _cleanup_orphan_ext_db()
    _build_sqlite_file()

    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.email == "admin@local").first()
        if admin is None:
            logger.warning("admin@local not found; skipping demo seed.")
            return

        # --- Fake connections (idempotent by owner + name) ---
        ds_created = 0
        ds_fixed = 0
        name_to_id: dict[str, int] = {}
        for name, kind, config, status in _FAKE_SOURCES:
            existing = (
                db.query(Datasource)
                .filter(Datasource.owner_id == admin.id, Datasource.name == name)
                .first()
            )
            if existing:
                name_to_id[name] = existing.id
                # Self-heal the SQLite row if it still points at an old (temp)
                # path from an earlier run - rewrite it to the stable file.
                if kind == "sqlite":
                    cfg = json.loads(existing.config_json or "{}")
                    if cfg.get("path") != config["path"]:
                        existing.config_json = json.dumps(config)
                        existing.status = status
                        ds_fixed += 1
                continue
            ds = Datasource(
                owner_id=admin.id, name=name, kind=kind,
                config_json=json.dumps(config), status=status,
            )
            db.add(ds)
            db.flush()
            name_to_id[name] = ds.id
            ds_created += 1

        # Repoint any sqlite datasource still pointing at an orphaned temp file
        # (left by earlier runs) to the stable demo file so Test/Ingest work.
        claude_tmp = (Path(tempfile.gettempdir()) / "claude").as_posix().lower()
        stable = str(_sqlite_path())
        for orphan in db.query(Datasource).filter(Datasource.kind == "sqlite").all():
            cfg = json.loads(orphan.config_json or "{}")
            p = str(cfg.get("path", ""))
            if p != stable and (claude_tmp in p.replace("\\", "/").lower() or not Path(p).exists()):
                cfg["path"] = stable
                orphan.config_json = json.dumps(cfg)
                orphan.status = "new"
                ds_fixed += 1

        sqlite_ds_id = name_to_id.get("Sample SQLite")

        # --- Demo chats (idempotent by owner + title) ---
        chat_created = 0
        for title, turns in _DEMO_CHATS:
            if (
                db.query(Chat)
                .filter(Chat.owner_id == admin.id, Chat.title == title)
                .first()
            ):
                continue
            chat = Chat(owner_id=admin.id, title=title, datasource_id=sqlite_ds_id)
            db.add(chat)
            db.flush()
            for question, result in turns:
                db.add(Message(chat_id=chat.id, role="user", content=question))
                db.add(Message(
                    chat_id=chat.id, role="assistant",
                    content=result["answer"],
                    result_json=json.dumps(result),
                ))
            chat_created += 1

        if ds_created or chat_created or ds_fixed:
            db.commit()
            logger.info(
                "Seeded demo data: %d connection(s), %d chat(s), %d path(s) fixed for admin@local.",
                ds_created, chat_created, ds_fixed,
            )
    finally:
        db.close()
