"""Postgres 행을 Neo4j에 넣는다"""
from pathlib import Path

from neo4j import GraphDatabase

from shop_kg.config import NEO4J_AUTH, NEO4J_URI
from shop_kg.extract import fetch_table

CYPHER_DIR = Path(__file__).parent.parent / "cypher"


def run_file(driver, filename, rows):
    query = (CYPHER_DIR / filename).read_text()
    summary = driver.execute_query(query, rows=rows).summary
    print(filename, len(rows), "행 ->", summary.counters)


def main():
    with GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH) as driver:
        # 5단계: 노드
        run_file(driver, "02_node_customer.cypher", fetch_table("customers"))
        run_file(driver, "02_node_order.cypher", fetch_table("orders"))
        run_file(driver, "02_node_product.cypher", fetch_table("products"))
        run_file(driver, "02_node_category.cypher", fetch_table("categories"))

        # 6단계: 관계
        run_file(driver, "03_rel_ordered.cypher", fetch_table("orders"))
        run_file(driver, "03_rel_contains.cypher", fetch_table("order_items"))
        run_file(driver, "03_rel_in_category.cypher", fetch_table("products"))
        run_file(driver, "03_rel_parent.cypher", fetch_table("categories"))


if __name__ == "__main__":
    main()
