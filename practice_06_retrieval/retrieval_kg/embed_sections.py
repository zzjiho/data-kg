"""정책 조각(Section)을 임베딩하고 벡터 인덱스를 만든다

질문도 같은 모델로 임베딩해야 비교가 되어서, 실습 2 상담 글과 같은 모델(text-embedding-3-small)을 쓴다.

uv run python -m retrieval_kg.embed_sections
"""
from cs_kg.embed import embed
from kg_common.runtime import connect

INDEX = """
CREATE VECTOR INDEX section_embedding IF NOT EXISTS
FOR (s:Section) ON s.embedding
OPTIONS {indexConfig: {`vector.dimensions`: 1536, `vector.similarity_function`: 'cosine'}}
"""


def main():
    with connect() as driver:
        driver.execute_query(INDEX)
        sections = driver.execute_query("MATCH (s:Section) RETURN s.id AS id, s.text AS text ORDER BY id").records
        vectors, tokens = embed([s["text"] for s in sections])
        driver.execute_query("""
            UNWIND $rows AS row
            MATCH (s:Section {id: row.id})
            CALL db.create.setNodeVectorProperty(s, 'embedding', row.embedding)
        """, rows=[{"id": s["id"], "embedding": v} for s, v in zip(sections, vectors)])
    print(f"조각 {len(sections)}개 임베딩, 토큰 {tokens}")


if __name__ == "__main__":
    main()
