"""상담 글 전체를 LLM으로 뽑고 정답표와 비교한다

uv run python -m cs_kg.grade v2-haiku          # Claude. 결과는 results/v2-haiku.json에 저장
uv run python -m cs_kg.grade v2-luna openai    # OpenAI로 비교
"""
import importlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

# 두 번째 인자로 openai를 주면 llm_openai.py를 쓴다
PROVIDER = sys.argv[2] if len(sys.argv) > 2 else "claude"
_llm = importlib.import_module("cs_kg.llm_openai" if PROVIDER == "openai" else "cs_kg.llm")
MODEL, extract = _llm.MODEL, _llm.extract

RESULTS_DIR = Path(__file__).parent.parent / "results"


def fetch_tickets():
    dsn = (
        f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} "
        f"user={os.environ['PG_USER']} password={os.environ['PG_PASSWORD']} "
        f"dbname={os.environ['PG_DB']}"
    )
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute("""
            SELECT t.id, t.text, p.name AS gold_product, l.issue AS gold_issue
            FROM tickets t
            JOIN ticket_labels l ON l.ticket_id = t.id
            JOIN products p      ON p.id = l.product_id
            ORDER BY t.id
        """).fetchall()


def run_one(ticket):
    result, usage = extract(ticket["text"])
    return {**ticket, "product": result.product, "issue": result.issue,
            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}


def main():
    tag = sys.argv[1]
    tickets = fetch_tickets()

    # LLM 호출은 기다리는 시간이 길어서 8개씩 동시에 보낸다
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(run_one, tickets))

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{tag}.json"
    out.write_text(json.dumps({"model": MODEL, "rows": rows}, ensure_ascii=False, indent=2))

    n = len(rows)
    product_ok = sum(r["product"] == r["gold_product"] for r in rows)
    issue_ok = sum(r["issue"] == r["gold_issue"] for r in rows)
    print(f"{tag} ({MODEL}) {n}건")
    print(f"  상품 정답 {product_ok}건 ({100 * product_ok / n:.0f}%)")
    print(f"  불만 정답 {issue_ok}건 ({100 * issue_ok / n:.0f}%)")
    print(f"  토큰 입력 {sum(r['input_tokens'] for r in rows)}, 출력 {sum(r['output_tokens'] for r in rows)}")
    print(f"  저장 {out}")


if __name__ == "__main__":
    main()
