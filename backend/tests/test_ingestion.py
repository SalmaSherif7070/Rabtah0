"""Tests for schema inspection and SQLite building."""
from __future__ import annotations

import sqlite3

from backend.app.ingestion.sqlite_builder import build_database, connect_readonly


def test_primary_keys_detected(inspected):
    expected = {
        "employees": "employee_id",
        "departments": "department_id",
        "projects": "project_id",
        "customers": "customer_id",
        "customer_addresses": "address_id",
        "product_categories": "category_id",
        "suppliers": "supplier_id",
        "orders": "order_id",
        "products": "product_id",
        "order_items": "order_item_id",
        "payments": "payment_id",
        "shipments": "shipment_id",
    }
    for name, pk in expected.items():
        assert inspected[name][0].primary_key == pk


def test_junction_table_has_no_single_pk(inspected):
    # employee_projects is a many-to-many junction; no single-column PK.
    assert inspected["employee_projects"][0].primary_key is None


def test_type_inference(inspected):
    employees = inspected["employees"][0]
    assert employees.column("salary").sqlite_type == "INTEGER"
    assert employees.column("employee_name").sqlite_type == "TEXT"
    products = inspected["products"][0]
    assert products.column("price").sqlite_type == "REAL"


def test_nullable_detection(inspected):
    employees = inspected["employees"][0]
    assert employees.column("salary").nullable is True
    assert employees.column("employee_id").nullable is False


def test_build_database_valid(tmp_path, inspected, relationships):
    db = tmp_path / "kb.db"
    report = build_database(db, inspected, relationships)
    assert report["valid"] is True
    assert report["foreign_key_violations"] == []
    assert report["enforced_foreign_keys"] >= 13


def test_circular_reference_loaded(tmp_path, inspected, relationships):
    db = tmp_path / "kb.db"
    build_database(db, inspected, relationships)
    conn = connect_readonly(db)
    # The circular departments.manager_id -> employees.employee_id join works.
    rows = conn.execute(
        "SELECT d.department_name, e.employee_name "
        "FROM departments d LEFT JOIN employees e ON d.manager_id = e.employee_id"
    ).fetchall()
    assert len(rows) == 8
    conn.close()


def test_foreign_keys_enforced_in_schema(tmp_path, inspected, relationships):
    db = tmp_path / "kb.db"
    build_database(db, inspected, relationships)
    conn = sqlite3.connect(str(db))
    fks = conn.execute("PRAGMA foreign_key_list(order_items)").fetchall()
    # order_items references both orders and products.
    referenced = {row[2] for row in fks}
    assert {"orders", "products"} <= referenced
    conn.close()
