"""PDF를 neo4j-graphrag로 읽어 그래프에 넣는다. 같은 파일을 다시 넣어도 결과가 같다

uv run python -m pdf_kg.build                    # data/pdfs 아래 전부
uv run python -m pdf_kg.build data/pdfs/a.pdf    # 골라서
"""
import asyncio
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase
from neo4j_graphrag.embeddings import OpenAIEmbeddings
from neo4j_graphrag.experimental.pipeline.kg_builder import SimpleKGPipeline
from neo4j_graphrag.llm import AnthropicLLM

load_dotenv()

BASE_DIR = Path(__file__).parent.parent
PDF_DIR = BASE_DIR / "data" / "pdfs"
RUNS_DIR = BASE_DIR / "runs"

MODEL = "claude-haiku-5-5"
# 100만 토큰당 달러. 프롬프트 10만 토큰 이하 기준 (platform.claude.com 가격표, 2026-11)
PRICE = {"input": 0.10, "output": 0.50}
KRW_PER_USD = 1400

ISSUES = ["방수 불량", "지퍼 고장", "코팅 벗겨짐", "배송 지연", "구성품 누락", "파손"]

# 라이브러리는 기존 Category, Issue 노드에 잇지 못하고 새로 만든다.
# 이름표가 겹치면 실습 1, 2 노드와 섞이고 Issue.name UNIQUE 에 걸려서 ProductType, Problem 으로 따로 받는다
POLICY_SCHEMA = {
    "node_types": [
        {"label": "Policy", "description": "보증 정책 문서의 한 판",
         "properties": [{"name": "name", "type": "STRING"},
                        {"name": "version", "type": "STRING", "description": "예: 2026"},
                        {"name": "effective_date", "type": "STRING", "description": "시행일, YYYY-MM-DD"}]},
        {"label": "WarrantyRule", "description": "표의 한 줄. 어떤 상품의 어떤 불만을 얼마 동안 어떻게 처리하는지",
         "properties": [{"name": "name", "type": "STRING", "description": "예: 2026 텐트 방수 불량"},
                        {"name": "period_months", "type": "INTEGER", "description": "보증 기간을 개월로. 일 단위면 비움"},
                        {"name": "period_days", "type": "INTEGER", "description": "신고 기한이 일 단위일 때"},
                        {"name": "remedy", "type": "STRING", "description": "무상 교환, 무상 수리 같은 처리"}]},
        {"label": "ProductType", "description": "보증 대상 상품 종류. 텐트, 침낭처럼 문서에 적힌 소분류 이름 그대로. "
                                                 "'모든 상품'이면 이름을 '공통'으로"},
        {"label": "Problem", "description": f"불만 종류. 가능하면 {', '.join(ISSUES)} 중 하나로, 그 밖이면 문서에 적힌 이름 그대로"},
    ],
    "relationship_types": ["IN_VERSION", "FOR_PRODUCT_TYPE", "FOR_PROBLEM"],
    "patterns": [
        ("WarrantyRule", "IN_VERSION", "Policy"),
        ("WarrantyRule", "FOR_PRODUCT_TYPE", "ProductType"),
        ("WarrantyRule", "FOR_PROBLEM", "Problem"),
    ],
    "additional_node_types": False,
    "additional_relationship_types": False,
    "additional_patterns": False,
}

# 파일 이름 앞부분으로 문서 종류를 고른다
SCHEMAS = {"warranty_policy": POLICY_SCHEMA}


class MeteredAnthropicLLM(AnthropicLLM):
    """호출마다 토큰 수를 더해 둔다"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.input_tokens = 0
        self.output_tokens = 0

    async def ainvoke(self, *args, **kwargs):
        response = await super().ainvoke(*args, **kwargs)
        if response.usage:
            self.input_tokens += response.usage.request_tokens or 0
            self.output_tokens += response.usage.response_tokens or 0
        return response


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def doc_type(path):
    return next((t for t in SCHEMAS if path.name.startswith(t)), None)


def stored_hash(driver, source):
    """이미 넣은 문서면 그때의 해시, 없으면 None. 넣다가 실패한 문서는 해시 없이 남아 있다"""
    records = driver.execute_query(
        "MATCH (d:Document {source: $source}) RETURN d.sha256 AS sha256", source=source
    ).records
    return (True, records[0]["sha256"]) if records else (False, None)


def delete_document(driver, source):
    # 두 판에 다 나오는 '텐트' 같은 엔티티는 다른 문서가 아직 쓰고 있어서, 이 문서에서만 나온 것만 지운다
    driver.execute_query("""
        MATCH (d:Document {source: $source})<-[:FROM_DOCUMENT]-(:Chunk)<-[:FROM_CHUNK]-(e:__Entity__)
        WHERE NOT EXISTS { (e)-[:FROM_CHUNK]->(:Chunk)-[:FROM_DOCUMENT]->(other:Document) WHERE other <> d }
        WITH DISTINCT e
        DETACH DELETE e
    """, source=source)
    driver.execute_query("""
        MATCH (d:Document {source: $source})
        OPTIONAL MATCH (c:Chunk)-[:FROM_DOCUMENT]->(d)
        DETACH DELETE c, d
    """, source=source)


async def build_one(driver, llm, embedder, path):
    kind = doc_type(path)
    if kind is None:
        return {"file": path.name, "status": "skipped", "reason": "설계도 없는 문서 종류"}

    source, sha = path.name, file_hash(path)
    exists, old_sha = stored_hash(driver, source)
    if exists and old_sha == sha:
        return {"file": source, "status": "unchanged"}
    if exists:
        delete_document(driver, source)

    pipeline = SimpleKGPipeline(
        llm=llm, driver=driver, embedder=embedder, schema=SCHEMAS[kind], from_file=True,
        # 기본값 IGNORE 는 추출에 실패한 청크를 조용히 건너뛰어서, 규칙이 빠져도 알 수 없다
        on_error="RAISE",
    )
    tokens_before = (llm.input_tokens, llm.output_tokens)
    started = time.monotonic()
    await pipeline.run_async(file_path=str(path), document_metadata={"source": source, "doc_type": kind})
    # 해시는 끝까지 성공한 뒤에 남긴다. 중간에 실패하면 해시가 없어서 다음 실행 때 지우고 다시 넣는다
    driver.execute_query("MATCH (d:Document {source: $source}) SET d.sha256 = $sha", source=source, sha=sha)

    return {
        "file": source,
        "status": "replaced" if exists else "added",
        "seconds": round(time.monotonic() - started, 1),
        "input_tokens": llm.input_tokens - tokens_before[0],
        "output_tokens": llm.output_tokens - tokens_before[1],
    }


async def main(paths):
    llm = MeteredAnthropicLLM(
        model_name=MODEL,
        # 라이브러리가 응답 첫 블록을 글자로 가정해서, 생각 블록이 먼저 오지 않게 끈다
        model_params={"max_tokens": 8000, "thinking": {"type": "disabled"}},
    )
    embedder = OpenAIEmbeddings(model="text-embedding-3-small")
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])

    results = []
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        for path in paths:
            try:
                result = await build_one(driver, llm, embedder, path)
            except Exception as e:
                result = {"file": path.name, "status": "failed", "error": f"{type(e).__name__}: {e}"}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False))

    usd = (llm.input_tokens * PRICE["input"] + llm.output_tokens * PRICE["output"]) / 1_000_000
    summary = {"model": MODEL, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
               "usd": round(usd, 4), "krw": round(usd * KRW_PER_USD, 1), "results": results}
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"build_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"토큰 입력 {llm.input_tokens}, 출력 {llm.output_tokens}, 약 {summary['krw']}원. 기록 {out.name}")

    if any(r["status"] == "failed" for r in results):
        sys.exit(1)


if __name__ == "__main__":
    targets = [Path(p) for p in sys.argv[1:]] or sorted(PDF_DIR.glob("*.pdf"))
    asyncio.run(main(targets))
