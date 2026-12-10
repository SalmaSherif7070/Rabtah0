"""Tests for evidence-based foreign-key detection."""
from __future__ import annotations


def _rel_set(relationships):
    return {
        (r.source_table, r.source_column, r.target_table, r.target_column)
        for r in relationships
    }


def test_expected_relationships_found(relationships):
    rels = _rel_set(relationships)
    expected = {
        ("employees", "department_id", "departments", "department_id"),
        ("projects", "department_id", "departments", "department_id"),
        ("employee_projects", "employee_id", "employees", "employee_id"),
        ("employee_projects", "project_id", "projects", "project_id"),
        ("departments", "manager_id", "employees", "employee_id"),
        ("orders", "customer_id", "customers", "customer_id"),
        ("order_items", "order_id", "orders", "order_id"),
        ("order_items", "product_id", "products", "product_id"),
        ("products", "category_id", "product_categories", "category_id"),
        ("products", "supplier_id", "suppliers", "supplier_id"),
        ("customer_addresses", "customer_id", "customers", "customer_id"),
        ("payments", "order_id", "orders", "order_id"),
        ("shipments", "order_id", "orders", "order_id"),
    }
    assert expected <= rels


def test_no_false_cross_domain_relationships(relationships):
    """No relationship should bridge the HR and e-commerce domains."""
    hr = {"employees", "departments", "projects", "employee_projects"}
    ecom = {
        "customers", "customer_addresses", "product_categories", "suppliers",
        "products", "orders", "order_items", "payments", "shipments",
    }
    for r in relationships:
        bridges = (
            (r.source_table in hr and r.target_table in ecom)
            or (r.source_table in ecom and r.target_table in hr)
        )
        assert not bridges, f"unexpected cross-domain link: {r.to_dict()}"


def test_no_spurious_numeric_relationships(relationships):
    """Plain numeric columns (quantity, allocation_percentage) are not FKs."""
    bad_sources = {
        ("employee_projects", "allocation_percentage"),
        ("order_items", "quantity"),
        ("order_items", "unit_price"),
        ("employees", "salary"),
    }
    present = {(r.source_table, r.source_column) for r in relationships}
    assert not (bad_sources & present)


def test_manager_id_flagged(relationships):
    """manager_id -> employees is a real but naming-ambiguous link; keep it,
    but it should be surfaced (confidence recorded)."""
    mgr = [r for r in relationships if r.source_column == "manager_id"]
    assert len(mgr) == 1
    assert mgr[0].confidence in {"strong", "ambiguous"}


def test_foreign_key_flags_set(inspected, relationships):
    # employee_projects.employee_id should be marked as a foreign key column.
    ep = inspected["employee_projects"][0]
    assert ep.column("employee_id").is_foreign_key is True
    assert ep.column("role").is_foreign_key is False
