"""Text2Cypher: LLM이 질문을 Cypher로 바꾸고, 그 Cypher를 실행해서 결과를 가져온다

스키마(노드, 관계, 속성 이름)는 라이브러리가 그래프를 읽어서 만들고, 이름만으로는 뜻을 모르는 속성에 설명을 덧붙인다.
LLM이 쓴 Cypher는 라이브러리가 EXPLAIN으로 먼저 보고, 데이터를 바꾸는 쿼리면 실행하지 않는다.

uv run python -m retrieval_kg.text2cypher "정책과 다르게 처리한 AS는 몇 건이야?"
uv run python -m retrieval_kg.text2cypher --plain "..."   # 설명 없이 자동 스키마만
"""
import argparse

from neo4j_graphrag.retrievers import Text2CypherRetriever
from neo4j_graphrag.schema import get_schema

from kg_common.llm import MODEL, cost, make_llm
from kg_common.runtime import connect

# 이름만 보고는 뜻을 알 수 없는 속성과 값
DESCRIPTIONS = """
속성 설명:
- ASRecord: AS 처리 내역 엑셀의 AS 접수 한 건
- ASRecord.decision: 실제로 처리한 방법(교환, 수리, 구성품 발송, 환불, 거절)
- ASRecord.should: 보증 정책대로라면 처리했어야 하는 방법
- ASRecord.policy_ok: 정책대로 처리했으면 true, 정책과 다르게 처리했으면 false, 사람이 확인해야 하면 null
- Issue.name 값: 파손, 구성품 누락, 방수 불량, 배송 지연, 지퍼 고장, 코팅 벗겨짐 등
- Cancel: 환불 거래 한 건. Cancel.amount는 환불한 금액(원)
- (Ticket)-[:ABOUT]->(Product)는 상담 글에 상품 이름이 적힌 경우에만 있다(150건 중 59건). 불만으로 상담을 찾을 때는 ABOUT을 조건에 넣지 말고 (Ticket)-[:REPORTS]->(Issue)로 찾는다
- 방수 불량은 텐트에만 있는 불만이다
"""


# 라이브러리 기본 프롬프트(Text2CypherTemplate)를 한국어로 옮긴 것. 뜻은 같다
PROMPT = """
할 일: 사용자 질문에 답하도록 Neo4j 그래프 데이터베이스를 조회하는 Cypher 문을 쓴다.

스키마:
{schema}

예시(없을 수 있음):
{examples}

질문:
{query_text}

스키마에 없는 속성이나 관계는 쓰지 않는다.
답에는 Cypher 문만 쓴다. ``` 같은 코드 블록 표시나 설명은 붙이지 않는다.

Cypher 문:
"""

# get_schema 가 붙이는 영어 제목. 노드, 관계, 속성 이름은 그래프에 있는 실제 이름이라 그대로 둔다
HEADINGS = {"Node properties:": "노드와 속성:", "Relationship properties:": "관계 속성:",
            "The relationships:": "관계:"}


def make_schema(driver, plain=False):
    # get_schema 안에서 두 줄이 돈다
    # - get_structured_schema(...): Neo4j에 물어봐서 목록을 표(데이터) 모양으로 받아 온다
    # - 바로 아래 줄 format_schema(structured_schema, ...): 그 표를 LLM에게 줄 수 있는 글로 바꾼다
    # 두 줄이 합쳐져서 LLM에게 주는 목록(스키마)이 된다. 질문과 상관없이 그래프만 보고 만든다
    schema = get_schema(driver)
    for english, korean in HEADINGS.items():
        schema = schema.replace(english, korean)
    return schema + ("" if plain else DESCRIPTIONS)


def make_retriever(driver, llm, plain=False):
    return Text2CypherRetriever(driver=driver, llm=llm, neo4j_schema=make_schema(driver, plain), custom_prompt=PROMPT)


def ask(retriever, question):
    result = retriever.search(query_text=question)
    return result.metadata["cypher"], [item.content for item in result.items]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--plain", action="store_true", help="속성 설명 없이 자동 스키마만 준다")
    args = parser.parse_args()

    llm = make_llm()
    with connect() as driver:
        cypher, rows = ask(make_retriever(driver, llm, args.plain), args.question)
    print("질문:", args.question)
    print("LLM이 쓴 Cypher:\n ", cypher.replace("\n", "\n  "))
    print("결과:")
    for row in rows[:20]:
        print(" ", row)
    print(f"({MODEL}, 토큰 {llm.input_tokens} + {llm.output_tokens}, {cost(llm.input_tokens, llm.output_tokens)['krw']}원)")


if __name__ == "__main__":
    main()
