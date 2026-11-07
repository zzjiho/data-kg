"""그래프에서 찾은 상담 기록을 LLM에 넘겨 말로 답하게 한다

uv run python -m cs_kg.answer 109 "이 고객은 지금까지 뭘 불편해했어?"
"""
import os
import sys
from pathlib import Path

from neo4j import GraphDatabase

from cs_kg.llm import MODEL, client

CYPHER_DIR = Path(__file__).parent.parent / "cypher"

PROMPT = (
    "너는 쇼핑몰 상담원을 돕는다. 아래 상담 기록만 근거로 질문에 답하라. "
    "기록에 없는 내용은 지어내지 말고, 상품이 비어 있으면 글에 적힌 표현을 그대로 써라. "
    "날짜와 상품을 들어 3문장 이내로 답하라."
)


def find_records(customer_id):
    """7단계의 질문 B 쿼리로 이 고객의 상담 기록을 찾는다"""
    query = (CYPHER_DIR / "07_customer_issues.cypher").read_text()
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        return driver.execute_query(query, customer_id=customer_id).records


def to_text(records):
    """LLM이 읽기 좋게 한 줄에 상담 하나씩 적는다"""
    lines = [f"고객: {records[0]['customer']}"]
    for r in records:
        created = r["created_at"].iso_format()[:10]
        lines.append(f"- {created} | 불만: {r['issue']} | 상품: {r['product'] or '(모름)'} | 글: {r['text']}")
    return "\n".join(lines)


def answer(customer_id, question):
    context = to_text(find_records(customer_id))
    response = client.responses.create(
        model=MODEL,
        instructions=PROMPT,
        input=f"[상담 기록]\n{context}\n\n[질문]\n{question}",
    )
    return context, response.output_text


if __name__ == "__main__":
    context, text = answer(int(sys.argv[1]), sys.argv[2])
    print(context)
    print()
    print(text)
