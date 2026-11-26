"""라우팅: LLM이 질문을 보고 검색 도구(Text2Cypher, VectorCypher, Hybrid)를 골라 부르고, 찾은 컨텍스트로 답을 생성한다

검색(retrieval): neo4j-graphrag 의 ToolsRetriever 가 도구를 고르고 실행한다. tool calling 은 kg_common/llm.py 의 invoke_with_tools
LLM 호출 한 번으로 도구를 고르고 끝난다. 결과를 보고 다시 도구를 부르는 루프(agentic RAG)는 아니다
보강과 생성(augmentation, generation): neo4j-graphrag 의 GraphRAG 가 컨텍스트를 프롬프트에 넣고 LLM이 답을 쓴다

uv run python -m retrieval_kg.router "장민준 고객이 '콜맨 맥스 텐트 또 빗물이 새요'라고 문의했어. 환불해 줘야 해?"
"""
import argparse
from functools import partial

from neo4j_graphrag.generation import GraphRAG, RagTemplate
from neo4j_graphrag.retrievers import ToolsRetriever, VectorCypherRetriever
from neo4j_graphrag.tool import Tool
from neo4j_graphrag.types import RetrieverResultItem

from kg_common.llm import MODEL, cost, make_embedder, make_llm
from kg_common.runtime import connect
from retrieval_kg.hybrid import search
from retrieval_kg.text2cypher import make_retriever

# 라이브러리 기본 지시문(영어)을 한국어로 옮긴 것. 뜻은 같다
SYSTEM = (
    "너는 사용자 질문에 맞는 검색 도구를 고르는 도우미다. 질문을 잘 읽고 답에 필요한 정보를 찾는 데 "
    "어떤 도구가 도움이 될지 정한다. 필요하면 여러 도구를 고르고, 맞는 도구가 없으면 고르지 않는다."
)

# 비슷한 상담 글을 찾은 뒤, 그래프를 따라가 쓴 고객과 불만을 같이 가져온다
SIMILAR_TICKETS = """
MATCH (c:Customer)-[:WROTE]->(node)
RETURN c.id AS customer_id, c.name AS customer, node.created_at AS created_at, node.text AS text,
       [(node)-[:REPORTS]->(i:Issue) | i.name] AS issues, score
"""
# 이름이 같은 고객이 있어서 그 상품을 산 고객만 남긴다.
# 상품 이름이 적힌 상담(ABOUT)만 세서, 같은 상품인지 확실한 신고만 반복 신고로 본다
CUSTOMER_COMPLAINTS = """
MATCH (c:Customer {name: $customer})-[:ORDERED]->(o:Order)-[:CONTAINS]->(p:Product {name: $product})
WITH c, p, collect({order_id: o.id, delivered_at: toString(date(o.delivered_at))}) AS orders
OPTIONAL MATCH (c)-[:WROTE]->(t:Ticket)-[:ABOUT]->(p)
WHERE (t)-[:REPORTS]->(:Issue {name: $issue})
WITH c, orders, t ORDER BY t.created_at
RETURN c.id AS customer_id, c.name AS customer, orders,
       [x IN collect(t) | toString(date(x.created_at)) + ' ' + x.text] AS tickets
"""

# 도구가 넘기는 검색어가 매번 달라서, 3개만 가져오면 필요한 조항이 빠질 때가 있다
POLICY_TOP = 5

# 라이브러리 기본 생성 프롬프트(RagTemplate)를 한국어로 옮기고, 두 줄을 더했다
RAG_PROMPT = RagTemplate(
    system_instructions=(
        "주어진 컨텍스트를 사용해 사용자 질문에 답한다. "
        # 상담원이 지금 받은 문의는 그래프에 아직 없어서, 이력의 횟수에 하나를 더해야 한다
        "질문에 고객 문의가 적혀 있으면 지금 막 들어온 새 문의라서 컨텍스트의 상담 이력에는 아직 없다. 신고 횟수를 셀 때 새 문의도 한 번으로 센다. "
        # 확인할 조건을 앞에 늘어놓다가 결론이 '아니요'로 시작했다가 뒤집히는 일이 있었다
        "첫 문장에 결론을 하나로 쓰고, 확인할 조건은 그 뒤에 쓴다."
    ),
    template="""컨텍스트:
{context}

예시:
{examples}

질문:
{query_text}

답:
""")


def string_param(description, enum=None):
    return {"type": "string", "description": description, "required": True, **({"enum": enum} if enum else {})}


def object_param(**properties):
    return {"type": "object", "description": "도구 인자", "properties": properties}


def policy_sections(driver, query_text):
    """Hybrid 검색(RRF + 메타데이터 필터링)으로 찾은 정책 청크 상위 몇 개의 본문"""
    ids = search(driver, query_text)[:POLICY_TOP]
    rows = driver.execute_query("MATCH (s:Section) WHERE s.id IN $ids RETURN s.id AS id, s.text AS text", ids=ids).records
    text = {r["id"]: r["text"] for r in rows}
    return "\n\n".join(f"[{i}]\n{text[i]}" for i in ids)


def customer_complaints(driver, customer, product, issue):
    """미리 짜 둔 Cypher로 고객 한 명이 한 상품으로 같은 불만을 신고한 상담을 센다"""
    rows = driver.execute_query(CUSTOMER_COMPLAINTS, customer=customer, product=product, issue=issue).records
    if not rows:
        return f"'{customer}' 고객 중에 '{product}'를 산 고객이 없다"
    lines = []
    for r in rows:
        orders = ", ".join(f"주문 {o['order_id']} (배송 {o['delivered_at']})" for o in r["orders"])
        tickets = "\n".join(f"  - {t}" for t in r["tickets"])
        lines.append(f"고객 {r['customer_id']} {r['customer']} | {orders}\n"
                     f"'{product}' '{issue}' 이전 신고 {len(r['tickets'])}건\n{tickets}")
    return "\n".join(lines)


def make_tools(driver, llm):
    text2cypher = make_retriever(driver, llm)
    vector_cypher = VectorCypherRetriever(driver, index_name="ticket_embedding",
                                          retrieval_query=SIMILAR_TICKETS, embedder=make_embedder())
    issues = [r["name"] for r in driver.execute_query("MATCH (i:Issue) RETURN i.name AS name ORDER BY name").records]

    def graph_data(query_text):
        # ToolsRetriever 는 도구 하나가 실패하면 다른 도구 결과까지 버려서, 여기서 실패를 글로 바꿔 돌려준다
        try:
            return text2cypher.search(query_text=query_text)
        except Exception as e:
            return f"graph_data 실패: {type(e).__name__}"

    def similar_tickets(query_text):
        return vector_cypher.search(query_text=query_text, top_k=5)

    return [
        Tool("customer_complaints",
             "고객 한 명이 한 상품으로 같은 불만을 전에 몇 번 신고했는지와 그 상품을 받은 날을 정확히 센다. "
             "반복 신고나 보증 기간을 판단할 때 쓴다. 상담 글에 상품 이름이 적힌 신고만 센다",
             partial(customer_complaints, driver),
             object_param(customer=string_param("고객 이름"), product=string_param("상품 이름. 예: 콜맨 맥스 텐트"),
                          issue=string_param("불만 종류", enum=issues))),
        Tool("graph_data",
             "쇼핑몰 그래프에서 고객, 주문, 상담, 불만, AS, 결제, 환불을 찾거나 센다. "
             "다른 도구로 안 되는 '몇 건', '누구', '얼마' 같은 질문에 쓴다",
             graph_data,
             object_param(query_text=string_param("그래프에서 찾을 내용을 한 문장으로"))),
        Tool("similar_tickets",
             "고객 상담 글 중에서 뜻이 비슷한 글 5개를 찾는다. 단어가 달라도 비슷한 문의를 찾을 때 쓴다",
             similar_tickets,
             object_param(query_text=string_param("비슷한 상담을 찾을 문의 글"))),
        Tool("policy",
             "보증 정책 문서(2025년판, 2026년판)에서 관련 조항을 찾는다. 환불, 교환, 보증 기간, 신고 기한 같은 규칙을 볼 때 쓴다",
             partial(policy_sections, driver),
             object_param(query_text=string_param("찾을 정책 내용. 판이 정해져 있으면 '2026판'처럼 적는다"))),
    ]


class CsToolsRetriever(ToolsRetriever):
    """컨텍스트에 도구 이름과 결과 본문만 넣는다. 기본 formatter 는 Record 전체를 글자로 바꿔 줄바꿈이 깨져 보인다"""

    def default_record_formatter(self, record):
        return RetrieverResultItem(content=f"[{record['tool_name']}]\n{record['content']}")


def make_rag(driver, llm):
    retriever = CsToolsRetriever(driver, llm, make_tools(driver, llm), system_instruction=SYSTEM)
    return GraphRAG(retriever, llm, prompt_template=RAG_PROMPT)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    args = parser.parse_args()

    llm = make_llm()
    with connect() as driver:
        result = make_rag(driver, llm).search(query_text=args.question, return_context=True)
    meta = result.retriever_result.metadata
    print("질문:", args.question)
    if "error" in meta:
        print("에러:", meta["error_type"], meta["error"])
    print("고른 도구:", meta.get("tools_selected"))
    for item in result.retriever_result.items:
        print(f"\n{item.content[:400]}")
    print("\n답:", result.answer)
    print(f"\n({MODEL}, 토큰 {llm.input_tokens} + {llm.output_tokens}, {cost(llm.input_tokens, llm.output_tokens)['krw']}원)")


if __name__ == "__main__":
    main()
