"""그래프에 들어간 보증 규칙과 텐트 사양을 answers.json 과 맞춰 본다

uv run python -m pdf_kg.grade
"""
import json
import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

BASE_DIR = Path(__file__).parent.parent
ANSWERS = BASE_DIR / "data" / "answers.json"
RUNS_DIR = BASE_DIR / "runs"

# 관계가 빠진 규칙도 null 로 남겨야 '규칙 빠짐' 과 '연결 빠짐' 을 구분할 수 있다
RULES_QUERY = """
MATCH (r:WarrantyRule)-[:IN_VERSION]->(p:Policy)
OPTIONAL MATCH (r)-[:FOR_PRODUCT_TYPE]->(t:ProductType)
OPTIONAL MATCH (r)-[:FOR_PROBLEM]->(pr:Problem)
RETURN p.version AS version, t.name AS product_type, pr.name AS problem,
       r.period_months AS period_months, r.period_days AS period_days
"""

TENTS_QUERY = "MATCH (t:Tent) RETURN t.model_no AS model_no, properties(t) AS props"
TENT_FIELDS = ["name", "capacity", "weight_kg", "fly_waterproof_mm", "floor_waterproof_mm",
               "fly_material", "floor_material", "pole", "setup_minutes"]


def expected_rules():
    policies = json.loads(ANSWERS.read_text())["policies"]
    return {(year, r["product_type"], r["problem"]): (r["period_months"], r["period_days"])
            for year, p in policies.items() for r in p["rules"]}


def actual_rules(driver):
    records = driver.execute_query(RULES_QUERY).records
    return [((r["version"], r["product_type"], r["problem"]), (r["period_months"], r["period_days"]))
            for r in records]


def expected_tents():
    # 이름은 LLM 이 띄어쓰기만 달리 적어도 다른 텐트가 되어서, 열쇠는 모델 번호로 한다
    manuals = json.loads(ANSWERS.read_text())["manuals"]
    return {m["model_no"]: {f: m[f] for f in TENT_FIELDS} for m in manuals}


def actual_tents(driver):
    records = driver.execute_query(TENTS_QUERY).records
    return [(r["model_no"], {f: r["props"].get(f) for f in TENT_FIELDS}) for r in records]


def grade(expected, actual):
    got, duplicated = {}, []
    for key, value in actual:
        # 같은 열쇠가 두 번 뽑히면 dict 가 하나를 덮어써서 안 보이니 따로 센다
        if key in got:
            duplicated.append(key)
        got[key] = value

    missing = sorted((k for k in expected if k not in got), key=str)
    extra = sorted((k for k in got if k not in expected), key=str)
    wrong = sorted(((k, expected[k], got[k]) for k in expected if k in got and got[k] != expected[k]), key=str)
    return {
        "expected": len(expected),
        "extracted": len(actual),
        "correct": len(expected) - len(missing) - len(wrong),
        "recall": round((len(expected) - len(missing)) / len(expected), 3) if expected else 0.0,
        "precision": round((len(got) - len(extra)) / len(got), 3) if got else 0.0,
        "missing": missing, "wrong": wrong, "extra": extra, "duplicated": duplicated,
    }


def diff(want, have):
    if isinstance(want, dict):
        return ", ".join(f"{f} 정답 {want[f]}, 그래프 {have[f]}" for f in want if want[f] != have[f])
    return f"정답 {want}, 그래프 {have}"


def show(title, result, describe):
    print(f"{title}  정답 {result['expected']}, 뽑음 {result['extracted']}, 맞음 {result['correct']}  "
          f"재현율 {result['recall']}  정밀도 {result['precision']}")
    for k in result["missing"]:
        print(f"  빠짐    {describe(k)}")
    for k, want, have in result["wrong"]:
        print(f"  값 틀림 {describe(k)}  {diff(want, have)}")
    for k in result["extra"]:
        print(f"  여분    {describe(k)}")
    for k in result["duplicated"]:
        print(f"  중복    {describe(k)}")


def main():
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        rules, tents = actual_rules(driver), actual_tents(driver)
    expected = expected_rules()

    report = {"policies": {}}
    for version in sorted({k[0] for k in expected} | {k[0] for k, _ in rules}, key=str):
        result = grade({k: v for k, v in expected.items() if k[0] == version}, [r for r in rules if r[0][0] == version])
        report["policies"][version] = result
        show(f"보증 {version}", result, lambda k: f"{k[1]} / {k[2]}")

    report["manuals"] = grade(expected_tents(), tents)
    show("설명서  ", report["manuals"], str)

    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"grade_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"기록 {out.name}")


if __name__ == "__main__":
    main()
