"""전체 채점: 질문 11개를 라우팅과 벡터 검색만 쓴 RAG로 각각 답하게 하고, LLM as judge 로 정답과 맞춰 본다

- 라우팅: router.py 의 ToolsRetriever + GraphRAG
- 벡터 RAG: 질문을 임베딩해 상담 글과 정책 청크를 벡터 검색으로만 찾고, 같은 생성 프롬프트로 답한다
- 채점: 답이 글이라 숫자 비교가 안 되어서, LLM이 정답표와 답을 보고 맞았는지 판정한다 (LLM as judge).
  판정은 답을 쓰는 Haiku 보다 강한 Sonnet 이 한다

uv run python -m retrieval_kg.grade_router           # 질문마다 3번
uv run python -m retrieval_kg.grade_router --runs 1
"""
import argparse
import json
from pathlib import Path

from pydantic import BaseModel

from cs_kg.embed import embed
from kg_common.llm import JUDGE_MODEL, cost, make_llm
from kg_common.runtime import connect, write_run
from retrieval_kg.router import RAG_PROMPT, make_rag
from retrieval_kg.grade_text2cypher import customer_names

BASE = Path(__file__).parent.parent
QUESTIONS = BASE / "data" / "questions.json"
VECTOR_TOP = 5

# 벡터 RAG 의 검색: 상담 글과 정책 청크를 각각 벡터 검색으로 찾는다
VECTOR_SEARCH = """
CALL () {
  CALL db.index.vector.queryNodes('ticket_embedding', $top, $v) YIELD node, score
  MATCH (c:Customer)-[:WROTE]->(node)
  RETURN '[상담] ' + c.name + ' | ' + toString(date(node.created_at)) + ' | ' + node.text AS text, score
  UNION ALL
  CALL db.index.vector.queryNodes('section_embedding', $top, $v) YIELD node, score
  RETURN '[정책 ' + node.id + ']\\n' + node.text AS text, score
}
RETURN text ORDER BY score DESC
"""

JUDGE_PROMPT = """너는 채점자다. 정답표와 답을 비교해 답이 맞았는지 판정한다.

질문: {question}
정답: {answer}
답에 꼭 들어가야 하는 내용: {must_include}

채점할 답:
{response}

판정 기준:
- 답의 결론이 정답과 같으면 맞다. 표현이 달라도 뜻이 같으면 맞다.
- 정답이 목록이면 목록을 빠짐없이 말하고 정답에 없는 것을 더하지 않아야 맞다.
- 꼭 들어가야 하는 내용이 있으면 그 내용이 답에 있어야 맞다.
- 모른다고 하거나 확인이 필요하다고만 하면 틀리다."""


class Verdict(BaseModel):
    correct: bool
    reason: str


def gold_text(q, names):
    """채점자에게 보여 줄 정답. 고객은 id 대신 이름으로 바꾼다"""
    if q.get("answer_type") == "customer_ids":
        return ", ".join(f"{names[i]}(고객 {i})" for i in q["answer"])
    if isinstance(q["answer"], list):
        return ", ".join(q["answer"])
    return str(q["answer"])


def vector_rag(driver, llm, question):
    [v], _ = embed([question])
    rows = driver.execute_query(VECTOR_SEARCH, top=VECTOR_TOP, v=v).records
    context = "\n".join(r["text"] for r in rows)
    prompt = RAG_PROMPT.format(query_text=question, context=context, examples="")
    return llm.invoke(prompt, system_instruction=RAG_PROMPT.system_instructions).content, None


def router_rag(rag, question):
    result = rag.search(query_text=question, return_context=True)
    return result.answer, result.retriever_result.metadata.get("tools_selected")


def judge(llm, q, gold, response):
    prompt = JUDGE_PROMPT.format(question=q["question"], answer=gold, must_include=", ".join(q.get("must_include", [])) or "없음",
                                 response=response)
    result = llm.invoke([{"role": "user", "content": prompt}], response_format=Verdict)
    return Verdict.model_validate_json(result.content)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    questions = json.loads(QUESTIONS.read_text())["questions"]
    llms = {"router": make_llm(), "vector": make_llm(), "judge": make_llm(JUDGE_MODEL)}
    report = []
    with connect() as driver:
        names = customer_names(driver, [i for q in questions if q.get("answer_type") for i in q["answer"]])
        rag = make_rag(driver, llms["router"])
        systems = {"router": lambda question: router_rag(rag, question),
                   "vector": lambda question: vector_rag(driver, llms["vector"], question)}
        for q in questions:
            gold = gold_text(q, names)
            row = {"id": q["id"], "split": q["split"], "method": q["method"], "question": q["question"]}
            for name, answer in systems.items():
                runs = []
                for _ in range(args.runs):
                    response, tools = answer(q["question"])
                    verdict = judge(llms["judge"], q, gold, response)
                    runs.append({"ok": verdict.correct, "why": verdict.reason, "tools": tools, "answer": response})
                row[name] = runs
            report.append(row)
            score = {name: sum(r["ok"] for r in row[name]) for name in systems}
            tools = sorted({t for r in row["router"] for t in (r["tools"] or [])})
            print(f"{q['id']:>2} [{q['split']:<7}] 라우팅 {score['router']}/{args.runs}  벡터 {score['vector']}/{args.runs}"
                  f"  도구 {tools}  {q['question']}")

    for split in ("tune", "holdout"):
        rows = [r for r in report if r["split"] == split]
        total = len(rows) * args.runs
        router_ok = sum(x["ok"] for r in rows for x in r["router"])
        vector_ok = sum(x["ok"] for r in rows for x in r["vector"])
        print(f"{split}: 라우팅 {router_ok}/{total}, 벡터 {vector_ok}/{total}")
    spent = {name: cost(llm.input_tokens, llm.output_tokens, llm.model_name) for name, llm in llms.items()}
    print("비용", {name: f"{c['krw']}원" for name, c in spent.items()})
    print("기록", write_run(BASE / "runs", "grade_router", {"runs": args.runs, "cost": spent, "report": report}).name)


if __name__ == "__main__":
    main()
