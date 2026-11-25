"""Text2Cypher 채점: questions.json 의 text2cypher 질문을 여러 번 돌려 정답과 맞춰 본다

LLM은 돌릴 때마다 Cypher를 조금씩 다르게 써서, 질문마다 여러 번 돌려 몇 번 맞았는지 센다.

uv run python -m retrieval_kg.grade_text2cypher           # 질문마다 3번
uv run python -m retrieval_kg.grade_text2cypher --runs 1
"""
import argparse
import json
from pathlib import Path

from kg_common.llm import cost, make_llm
from kg_common.runtime import connect, write_run
from retrieval_kg.text2cypher import make_retriever

BASE = Path(__file__).parent.parent
QUESTIONS = BASE / "data" / "questions.json"


def values(records):
    """결과 표의 모든 칸 값"""
    return [v for r in records for v in r.values()]


def customer_names(driver, ids):
    rows = driver.execute_query("MATCH (c:Customer) WHERE c.id IN $ids RETURN c.id AS id, c.name AS name", ids=ids).records
    return {r["id"]: r["name"] for r in rows}


def check(q, records, names):
    """맞았으면 (True, 설명), 틀렸으면 (False, 설명)"""
    found = values(records)
    if q.get("answer_type") == "customer_ids":
        ids = {r["id"] for r in records if isinstance(r.get("id"), int)} or {r.get("c.id") for r in records} - {None}
        if ids:
            got, gold = ids, set(q["answer"])
        else:
            # 이름만 돌려준 경우. 동명이인이 있으면 이름만으로는 못 가려서 이름 집합으로 비교한다
            got = {v for r in records for k, v in r.items() if "name" in k and isinstance(v, str)}
            gold = {names[i] for i in q["answer"]}
        return got == gold, f"정답 {len(gold)}, 찾음 {len(got)}, 빠짐 {len(gold - got)}, 엉뚱 {len(got - gold)}"
    if isinstance(q["answer"], list):
        got = {v for v in found if isinstance(v, str)} | {x for v in found if isinstance(v, list) for x in v}
        gold = set(q["answer"])
        return gold <= got and len(records) <= len(gold) + 1, f"정답 {sorted(gold)}, 결과 {len(records)}줄"
    hit = any(v == q["answer"] for v in found if isinstance(v, (int, float)) and not isinstance(v, bool))
    return hit, f"정답 {q['answer']}, 결과 {found[:3]}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    questions = [q for q in json.loads(QUESTIONS.read_text())["questions"] if q["method"] == "text2cypher"]
    llm = make_llm()
    report = []
    with connect() as driver:
        names = customer_names(driver, [i for q in questions if q.get("answer_type") for i in q["answer"]])
        retriever = make_retriever(driver, llm)
        for q in questions:
            runs = []
            for _ in range(args.runs):
                try:
                    # search() 는 결과를 글자로 바꿔 주어서, 표 그대로 받는 get_search_results 를 쓴다
                    result = retriever.get_search_results(query_text=q["question"])
                    records = [r.data() for r in result.records]
                    ok, why = check(q, records, names)
                    runs.append({"ok": ok, "why": why, "cypher": result.metadata["cypher"]})
                except Exception as e:  # 문법 오류나 거부도 틀린 것으로 센다
                    runs.append({"ok": False, "why": f"에러: {type(e).__name__}", "cypher": None})
            score = sum(r["ok"] for r in runs)
            report.append({"id": q["id"], "split": q["split"], "question": q["question"], "score": score, "runs": runs})
            print(f"{q['id']:>2} [{q['split']:<7}] {score}/{args.runs}  {q['question']}")
            for r in runs:
                if not r["ok"]:
                    print(f"     틀림: {r['why']}\n       {(r['cypher'] or '').replace(chr(10), ' ')[:200]}")

    spent = cost(llm.input_tokens, llm.output_tokens)
    for split in ("tune", "holdout"):
        rows = [r for r in report if r["split"] == split]
        print(f"{split}: {sum(r['score'] for r in rows)}/{len(rows) * args.runs}")
    print(f"비용 {spent['krw']}원")
    print("기록", write_run(BASE / "runs", "grade_text2cypher", {"runs": args.runs, "cost": spent, "report": report}).name)


if __name__ == "__main__":
    main()
