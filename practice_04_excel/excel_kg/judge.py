"""정책과 다르게 처리한 AS 를 그래프에서 찾고, 그게 응대 주의 고객에게 몰려 있는지 본다

판정 쿼리는 cypher/judge.cypher 에 있다. 찾은 결과를 answers.json 의 정답과 맞춰 본다.

uv run python -m excel_kg.judge
"""
import json
from pathlib import Path

from kg_common.runtime import connect, write_run

BASE_DIR = Path(__file__).parent.parent
QUERY = (BASE_DIR / "cypher" / "judge.cypher").read_text()
ANSWERS = BASE_DIR / "data" / "answers.json"


def judge(driver):
    rows = [r.data() for r in driver.execute_query(QUERY).records]
    found = [r for r in rows if r["should"] not in ("사람 확인", "규칙 없음") and r["should"] != r["decision"]]
    review = [r for r in rows if r["should"] in ("사람 확인", "규칙 없음")]
    return rows, found, review


def concentration(rows, found):
    """응대 주의 고객과 나머지 고객의 AS 중 정책과 다른 처리 비율"""
    flagged = {r["customer_id"] for r in rows if r["note_kind"] == "응대 주의"}
    found_ids = {r["as_no"] for r in found}
    out = {}
    for label, inside in [("응대 주의", True), ("나머지", False)]:
        mine = [r for r in rows if (r["customer_id"] in flagged) == inside]
        hits = sum(1 for r in mine if r["as_no"] in found_ids)
        out[label] = {"customers": len({r["customer_id"] for r in mine}), "records": len(mine), "found": hits,
                      "rate": round(hits / len(mine), 3) if mine else 0.0}
    return out


def grade(found):
    answers = {r["as_no"]: r for r in json.loads(ANSWERS.read_text())["records"]}
    want = {k for k, r in answers.items() if r["violation"]}
    got = {r["as_no"] for r in found}
    return {
        "expected": len(want), "found": len(got), "correct": len(want & got),
        "recall": round(len(want & got) / len(want), 3), "precision": round(len(want & got) / len(got), 3) if got else 0.0,
        "missed": sorted((k, answers[k]["violation"]) for k in want - got),
        "false_alarm": sorted(got - want),
    }


if __name__ == "__main__":
    with connect() as driver:
        rows, found, review = judge(driver)
    print(f"AS {len(rows)}건 중 정책과 다른 처리 {len(found)}건, 사람 확인 {len(review)}건")
    for r in found:
        print(f"  {r['as_no']}  {r['customer']}  {'·'.join(r['versions'])}판  정책 {r['should']}  실제 {r['decision']}"
              f"  {r['note_kind'] or ''}")
    for r in review:
        print(f"  확인 필요 {r['as_no']}  {r['customer']}  {r['should']}")
    share = concentration(rows, found)
    for label, s in share.items():
        print(f"{label} 고객 {s['customers']}명, AS {s['records']}건 중 정책과 다른 처리 {s['found']}건 ({s['rate']:.0%})")
    result = grade(found)
    print(f"정답 {result['expected']}건, 찾음 {result['found']}건, 맞음 {result['correct']}건  "
          f"재현율 {result['recall']}  정밀도 {result['precision']}")
    for k, kind in result["missed"]:
        print(f"  놓침  {k}  {kind}")
    for k in result["false_alarm"]:
        print(f"  오탐  {k}")
    print(f"기록 {write_run(BASE_DIR / 'runs', 'judge', {'found': found, 'review': review, 'share': share, 'grade': result}).name}")
