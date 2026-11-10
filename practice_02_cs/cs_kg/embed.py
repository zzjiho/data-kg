"""상담 글을 임베딩해서 Neo4j 상담 노드에 넣는다 (벡터 RAG 준비)

uv run python -m cs_kg.embed
"""
import os
from pathlib import Path

from neo4j import GraphDatabase

# Claude에는 임베딩 API가 없어서 OpenAI 임베딩을 쓴다
from cs_kg.llm_openai import client

EMBED_MODEL = "text-embedding-3-small"
CYPHER_DIR = Path(__file__).parent.parent / "cypher"


def embed(texts):
    """글 여러 개를 한 번에 임베딩한다. 글 하나가 숫자 1536개가 된다"""
    response = client.embeddings.create(model=EMBED_MODEL, input=texts)
    return [d.embedding for d in response.data], response.usage.total_tokens


def main():
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        driver.execute_query((CYPHER_DIR / "08_vector_index.cypher").read_text())
        tickets = driver.execute_query("MATCH (t:Ticket) RETURN t.id AS id, t.text AS text ORDER BY id").records
        vectors, tokens = embed([t["text"] for t in tickets])
        rows = [{"id": t["id"], "embedding": v} for t, v in zip(tickets, vectors)]
        driver.execute_query((CYPHER_DIR / "09_set_embedding.cypher").read_text(), rows=rows)
    print(len(rows), "건 임베딩, 토큰", tokens)


if __name__ == "__main__":
    main()
