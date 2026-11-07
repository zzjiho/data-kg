"""LLM이 뽑은 결과를 실습 1 그래프에 붙인다

uv run python -m cs_kg.load v2-luna    # results/v2-luna.json을 넣는다
"""
import json
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from neo4j import GraphDatabase
from psycopg.rows import dict_row

load_dotenv()

BASE_DIR = Path(__file__).parent.parent
CYPHER_DIR = BASE_DIR / "cypher"
RESULTS_DIR = BASE_DIR / "results"


def fetch_tickets():
    """상담 글 원본을 Postgres에서 읽는다. 정답표는 읽지 않는다"""
    dsn = (
        f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} "
        f"user={os.environ['PG_USER']} password={os.environ['PG_PASSWORD']} "
        f"dbname={os.environ['PG_DB']}"
    )
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute("SELECT id, customer_id, created_at, text FROM tickets").fetchall()


def fetch_extracted(tag):
    """LLM이 뽑은 상품과 불만을 결과 파일에서 읽는다"""
    rows = json.loads((RESULTS_DIR / f"{tag}.json").read_text())["rows"]
    return [{"id": r["id"], "product": r["product"], "issue": r["issue"]} for r in rows]


def run_file(driver, filename, rows):
    query = (CYPHER_DIR / filename).read_text()
    summary = driver.execute_query(query, rows=rows).summary
    print(filename, len(rows), "행 ->", summary.counters)


def main():
    tag = sys.argv[1]
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        run_file(driver, "03_node_ticket.cypher", fetch_tickets())
        extracted = fetch_extracted(tag)
        run_file(driver, "04_rel_reports.cypher", extracted)
        run_file(driver, "05_rel_about.cypher", extracted)


if __name__ == "__main__":
    main()
