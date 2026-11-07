"""RDB 행 수와 그래프 개수가 같은지 확인한다"""
import pytest
from neo4j import GraphDatabase

from shop_kg.config import NEO4J_AUTH, NEO4J_URI
from shop_kg.extract import fetch_table


@pytest.fixture(scope="module")
def driver():
    with GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH) as d:
        yield d


def count(driver, query):
    return driver.execute_query(query).records[0][0]


@pytest.mark.parametrize("label, table", [
    ("Customer", "customers"),
    ("Order", "orders"),
    ("Product", "products"),
    ("Category", "categories"),
])
def test_node_count(driver, label, table):
    assert count(driver, f"MATCH (n:{label}) RETURN count(n)") == len(fetch_table(table))


@pytest.mark.parametrize("rel, table", [
    ("ORDERED", "orders"),
    ("CONTAINS", "order_items"),
    ("IN_CATEGORY", "products"),
])
def test_rel_count(driver, rel, table):
    assert count(driver, f"MATCH ()-[r:{rel}]->() RETURN count(r)") == len(fetch_table(table))


def test_parent_count(driver):
    # 대분류는 parent_id가 null이라 선이 없다
    expected = len([row for row in fetch_table("categories") if row["parent_id"] is not None])
    assert count(driver, "MATCH ()-[r:PARENT]->() RETURN count(r)") == expected
