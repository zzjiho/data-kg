"""같은 새 문의를 벡터 RAG와 GraphRAG로 답하게 하고 나란히 본다

uv run python -m cs_kg.compare
"""
import os
from pathlib import Path

from neo4j import GraphDatabase

from cs_kg.answer import to_text
from cs_kg.embed import embed
from cs_kg.llm import MODEL, client, extract

CYPHER_DIR = Path(__file__).parent.parent / "cypher"

# 상담원에게 들어온 새 문의. 그래프에는 아직 없는 글이다
CUSTOMER_ID = 109
NEW_TICKET = "콜맨 맥스 텐트 또 빗물이 새요. 이번이 몇 번째인지 모르겠네요."
QUESTION = "이 고객이 전에도 비슷한 문제를 겪었나? 이 상품에 같은 불만이 지금까지 몇 건 들어왔나?"

PROMPT = (
    "너는 쇼핑몰 상담원을 돕는다. 아래 자료만 근거로 질문에 답하라. "
    "자료로 알 수 없는 건 모른다고 하라. 3문장 이내로 답하라."
)


def cypher(name):
    return (CYPHER_DIR / name).read_text()


def ask(context):
    response = client.responses.create(
        model=MODEL,
        instructions=PROMPT,
        input=f"[새 문의]\n{NEW_TICKET}\n\n[자료]\n{context}\n\n[질문]\n{QUESTION}",
    )
    return response.output_text


def vector_rag(driver):
    """새 문의와 비슷한 상담 글 5개를 찾아 자료로 쓴다"""
    [vector], _ = embed([NEW_TICKET])
    records = driver.execute_query(cypher("10_similar_tickets.cypher"), k=5, embedding=vector).records
    return "\n".join(f"- {r['customer']} | {r['created_at'].iso_format()[:10]} | {r['text']}" for r in records)


def graph_rag(driver):
    """새 문의에서 상품과 불만을 뽑고, 그래프에서 고객 이력과 상품별 불만 수를 찾아 자료로 쓴다"""
    found, _ = extract(NEW_TICKET)
    history = driver.execute_query(cypher("07_customer_issues.cypher"), customer_id=CUSTOMER_ID).records
    [count] = driver.execute_query(
        cypher("11_product_issue_count.cypher"), product=found.product, issue=found.issue
    ).records
    return (
        f"[이 고객의 상담 이력]\n{to_text(history)}\n\n"
        f"[{found.product}의 '{found.issue}' 상담 수] {count['tickets']}건"
    )


def main():
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        for name, build in [("벡터 RAG", vector_rag), ("GraphRAG", graph_rag)]:
            context = build(driver)
            print(f"===== {name} ({MODEL}) =====")
            print(context)
            print("\n답:", ask(context), "\n")


if __name__ == "__main__":
    main()
