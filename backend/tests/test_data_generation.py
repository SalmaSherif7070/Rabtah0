"""Tests for the synthetic dataset generator."""
from __future__ import annotations

import csv
from pathlib import Path

from backend.app.data.generate_data import generate_all

EXPECTED_TABLES = {
    "employees", "departments", "projects", "employee_projects",
    "customers", "customer_addresses", "product_categories", "suppliers",
    "products", "orders", "order_items", "payments", "shipments",
}


def _read(path):
    return list(csv.DictReader(open(path, encoding="utf-8")))


def test_all_tables_created(tmp_path):
    counts = generate_all(tmp_path)
    assert set(counts) == EXPECTED_TABLES
    for name in EXPECTED_TABLES:
        assert (tmp_path / f"{name}.csv").exists()


def test_reproducible(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    generate_all(a)
    generate_all(b)
    for name in EXPECTED_TABLES:
        assert (a / f"{name}.csv").read_text() == (b / f"{name}.csv").read_text()


def test_primary_keys_unique(tmp_path):
    generate_all(tmp_path)
    for name, pk in [
        ("employees", "employee_id"),
        ("departments", "department_id"),
        ("projects", "project_id"),
        ("customers", "customer_id"),
        ("customer_addresses", "address_id"),
        ("product_categories", "category_id"),
        ("suppliers", "supplier_id"),
        ("orders", "order_id"),
        ("products", "product_id"),
        ("order_items", "order_item_id"),
        ("payments", "payment_id"),
        ("shipments", "shipment_id"),
    ]:
        rows = _read(tmp_path / f"{name}.csv")
        ids = [r[pk] for r in rows]
        assert len(ids) == len(set(ids)), f"{name}.{pk} not unique"


def test_foreign_keys_reference_existing(tmp_path):
    generate_all(tmp_path)
    emp_ids = {r["employee_id"] for r in _read(tmp_path / "employees.csv")}
    proj_ids = {r["project_id"] for r in _read(tmp_path / "projects.csv")}
    for r in _read(tmp_path / "employee_projects.csv"):
        assert r["employee_id"] in emp_ids
        assert r["project_id"] in proj_ids

    cust_ids = {r["customer_id"] for r in _read(tmp_path / "customers.csv")}
    for r in _read(tmp_path / "orders.csv"):
        assert r["customer_id"] in cust_ids

    # Enriched e-commerce foreign keys reference existing parents.
    order_ids = {r["order_id"] for r in _read(tmp_path / "orders.csv")}
    cat_ids = {r["category_id"] for r in _read(tmp_path / "product_categories.csv")}
    sup_ids = {r["supplier_id"] for r in _read(tmp_path / "suppliers.csv")}
    for r in _read(tmp_path / "products.csv"):
        assert r["category_id"] in cat_ids
        assert r["supplier_id"] in sup_ids
    for r in _read(tmp_path / "customer_addresses.csv"):
        assert r["customer_id"] in cust_ids
    for r in _read(tmp_path / "payments.csv"):
        assert r["order_id"] in order_ids
    for r in _read(tmp_path / "shipments.csv"):
        assert r["order_id"] in order_ids


def test_contains_nulls_and_unassigned(tmp_path):
    generate_all(tmp_path)
    employees = _read(tmp_path / "employees.csv")
    # Some NULL salaries / departments exist.
    assert any(r["salary"] == "" for r in employees)
    assert any(r["department_id"] == "" for r in employees)
    # Some employees are not assigned to any project.
    assigned = {r["employee_id"] for r in _read(tmp_path / "employee_projects.csv")}
    assert any(r["employee_id"] not in assigned for r in employees)
