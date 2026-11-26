"""Hybrid 검색: 정책 청크(Section)를 전문 검색과 벡터 검색으로 각각 찾고, 두 순위를 합친다

합치는 방법 세 가지를 비교한다.
- naive: neo4j-graphrag HybridRetriever 기본값. 검색마다 점수를 1등 점수로 나눠 0~1로 맞춘 뒤 둘 중 큰 값
- linear: 맞춘 점수를 alpha 대 1-alpha로 더한다 (라이브러리의 다른 옵션)
- rrf: 점수 대신 순위로 합친다. 1/(60+순위)를 더한다. 라이브러리에는 없어서 직접 짠다

uv run python -m retrieval_kg.hybrid
"""
import json
import re
from pathlib import Path

from cs_kg.embed import embed
from kg_common.runtime import connect

BASE = Path(__file__).parent.parent
QUESTIONS = BASE / "data" / "questions.json"
# 질문마다 1등으로 나와야 하는 청크. 판을 안 정한 질문은 두 판 다 정답으로 본다
GOLD = {3: {"2026-7.3"}, 10: {"2026-2.1", "2025-2.1"}, 11: {"2026-제6장"}}
TOP = 10
RRF_K = 60
# 전문 검색(Lucene)에서 특별한 뜻이 있는 글자. 질문의 '?' 가 와일드카드로 읽히지 않게 앞에 \ 를 붙인다
LUCENE_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
# 질문에 적힌 정책 판. "2026판", "2026년판", "2026 보증"
EDITION = re.compile(r"(20\d\d)\s*(년판|판|보증)")


def fulltext(driver, question):
    rows = driver.execute_query(
        "CALL db.index.fulltext.queryNodes('section_text', $q, {limit: $top}) YIELD node, score "
        "RETURN node.id AS id, score", q=LUCENE_SPECIAL.sub(r"\\\1", question), top=TOP).records
    return [(r["id"], r["score"]) for r in rows]


def vector(driver, question):
    [v], _ = embed([question])
    rows = driver.execute_query(
        "CALL db.index.vector.queryNodes('section_embedding', $top, $v) YIELD node, score "
        "RETURN node.id AS id, score", top=TOP, v=v).records
    return [(r["id"], r["score"]) for r in rows]


def normalized(hits):
    best = hits[0][1] if hits else 1
    return {i: s / best for i, s in hits}


def naive(ft, vec):
    a, b = normalized(ft), normalized(vec)
    return {i: max(a.get(i, 0), b.get(i, 0)) for i in a | b}


def linear(ft, vec, alpha=0.5):
    a, b = normalized(ft), normalized(vec)
    return {i: alpha * b.get(i, 0) + (1 - alpha) * a.get(i, 0) for i in a | b}


def rrf(ft, vec):
    scores = {}
    for hits in (ft, vec):
        for rank, (i, _) in enumerate(hits, start=1):
            scores[i] = scores.get(i, 0) + 1 / (RRF_K + rank)
    return scores


def ranking(scores):
    return [i for i, _ in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]


def filter_edition(question, order):
    """메타데이터 필터링: 질문에 판이 적혀 있으면 그 판 청크만 남긴다. 두 판은 글이 거의 같아 검색으로는 못 가린다"""
    year = EDITION.search(question)
    return [i for i in order if i.startswith(year[1])] if year else order


def search(driver, question, how="rrf"):
    ft, vec = fulltext(driver, question), vector(driver, question)
    merged = {"naive": naive, "linear": linear, "rrf": rrf}[how](ft, vec)
    return filter_edition(question, ranking(merged))


def rank_of(order, gold):
    return next((n for n, i in enumerate(order, start=1) if i in gold), None)


def main():
    questions = {q["id"]: q for q in json.loads(QUESTIONS.read_text())["questions"]}
    with connect() as driver:
        for qid, gold in GOLD.items():
            q = questions[qid]
            ft, vec = fulltext(driver, q["question"]), vector(driver, q["question"])
            orders = {"전문 검색만": [i for i, _ in ft], "벡터 검색만": [i for i, _ in vec],
                      "naive": ranking(naive(ft, vec)), "linear": ranking(linear(ft, vec)), "rrf": ranking(rrf(ft, vec))}
            print(f"{qid} [{q['split']}] {q['question']}  (정답 {', '.join(sorted(gold))})")
            for name, order in orders.items():
                order = filter_edition(q["question"], order)
                r = rank_of(order, gold)
                print(f"   {name:<8} 정답 순위 {r or '없음':<3}  상위 3: {order[:3]}")


if __name__ == "__main__":
    main()
