"""소스가 무엇이든 같은 순서로 그래프를 만든다

1. 파일, schema, 모델로 해시를 잰다
2. 그래프에 같은 해시가 있으면 건너뛴다 (unchanged)
3. 다르면 옛 노드를 지운다 (공유하는 '텐트' 같은 건 남긴다)
4. 소스의 방법대로 뽑아 넣는다 (실패하면 멈춘다)
5. 끝까지 성공하면 해시를 남긴다
6. 기존 그래프에 잇고, 정답과 맞춰 보고, runs/ 에 기록한다
"""
import asyncio
import hashlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from kg_common import grade
from kg_common.llm import MODEL, cost, make_embedder, make_llm
from kg_common.runtime import connect, write_run


@dataclass
class Context:
    driver: object
    llm: object
    embedder: object


def build_hash(path, source):
    """파일이나 소스 설정 중 하나라도 바뀌면 달라진다"""
    h = hashlib.sha256(path.read_bytes())
    for name in source.companions:
        h.update((path.parent / name).read_bytes())
    h.update(source.fingerprint().encode())
    return h.hexdigest()


def stored_hash(driver, name):
    """이미 넣은 문서면 그때의 해시. 넣다가 실패한 문서는 해시 없이 남아 있다"""
    records = driver.execute_query(
        "MATCH (d:Document {source: $source}) RETURN d.sha256 AS sha256", source=name
    ).records
    return (True, records[0]["sha256"]) if records else (False, None)


def delete_document(driver, name):
    # 표 소스(TableSource)는 청크 없이 노드를 문서에 바로 붙인다
    driver.execute_query("""
        MATCH (d:Document {source: $source})<-[:FROM_DOCUMENT]-(e)
        WHERE NOT e:Chunk
        DETACH DELETE e
    """, source=name)
    # 두 판에 다 나오는 '텐트' 같은 엔티티는 다른 문서가 아직 쓰고 있어서, 이 문서에서만 나온 것만 지운다
    driver.execute_query("""
        MATCH (d:Document {source: $source})<-[:FROM_DOCUMENT]-(:Chunk)<-[:FROM_CHUNK]-(e:__Entity__)
        WHERE NOT EXISTS { (e)-[:FROM_CHUNK]->(:Chunk)-[:FROM_DOCUMENT]->(other:Document) WHERE other <> d }
        WITH DISTINCT e
        DETACH DELETE e
    """, source=name)
    driver.execute_query("""
        MATCH (d:Document {source: $source})
        OPTIONAL MATCH (c:Chunk)-[:FROM_DOCUMENT]->(d)
        DETACH DELETE c, d
    """, source=name)


async def build_one(ctx, source, path, force):
    sha = build_hash(path, source)
    exists, old_sha = stored_hash(ctx.driver, path.name)
    if exists and old_sha == sha and not force:
        return {"file": path.name, "status": "unchanged"}
    if exists:
        delete_document(ctx.driver, path.name)

    tokens_before = (ctx.llm.input_tokens, ctx.llm.output_tokens)
    started = time.monotonic()
    extra = await source.load(path, ctx) or {}
    # 해시는 끝까지 성공한 뒤에 남긴다. 중간에 실패하면 해시가 없어서 다음 실행 때 지우고 다시 넣는다
    ctx.driver.execute_query("MATCH (d:Document {source: $source}) SET d.sha256 = $sha", source=path.name, sha=sha)

    return {
        "file": path.name,
        "status": "replaced" if exists else "added",
        "seconds": round(time.monotonic() - started, 1),
        "input_tokens": ctx.llm.input_tokens - tokens_before[0],
        "output_tokens": ctx.llm.output_tokens - tokens_before[1],
        **extra,
    }


def link(driver, sources):
    return {name: count for source in sources for name, count in source.relink(driver).items()}


async def build(sources, paths, runs_dir, force=False):
    llm, embedder = make_llm(), make_embedder()
    results = []
    with connect() as driver:
        ctx = Context(driver, llm, embedder)
        for path in paths:
            source = next((s for s in sources if s.matches(path)), None)
            owner = next((s for s in sources if path.name in s.companions), None)
            try:
                if owner is not None:
                    result = {"file": path.name, "status": "companion", "of": owner.name}
                elif source is None:
                    result = {"file": path.name, "status": "skipped", "reason": "맞는 소스가 없는 파일"}
                else:
                    result = await build_one(ctx, source, path, force)
            except Exception as e:
                result = {"file": path.name, "status": "failed", "error": f"{type(e).__name__}: {e}"}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False))

        links = link(driver, sources)
        print("다리", json.dumps(links, ensure_ascii=False))
        report = grade.run(driver, sources)

    spent = cost(llm.input_tokens, llm.output_tokens)
    summary = {"model": MODEL, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens, **spent,
               "results": results, "links": links, "grade": report}
    out = write_run(runs_dir, "build", summary)
    print(f"토큰 입력 {llm.input_tokens}, 출력 {llm.output_tokens}, 약 {spent['krw']}원. 기록 {out.name}")

    if any(r["status"] == "failed" for r in results):
        sys.exit(1)


def main(sources, data_dir, runs_dir):
    """build 명령의 진입점. --force 면 해시가 같아도 다시 넣는다"""
    args = [a for a in sys.argv[1:] if a != "--force"]
    paths = [Path(p) for p in args] or sorted(p for p in data_dir.iterdir() if p.is_file())
    asyncio.run(build(sources, paths, runs_dir, force="--force" in sys.argv))
