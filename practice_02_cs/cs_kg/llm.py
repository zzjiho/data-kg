"""상담 글 하나에서 상품과 불만을 LLM(Claude)으로 뽑고, 찾은 자료로 답을 만든다"""
import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

MODEL = "claude-haiku-5-5"
client = anthropic.Anthropic()


class Extracted(BaseModel):
    product: str  # 글에 적힌 상품
    issue: str    # 고객의 불만


ISSUES = ["방수 불량", "지퍼 고장", "코팅 벗겨짐", "배송 지연", "구성품 누락", "파손"]

PROMPT = (
    "쇼핑몰 상담 글에서 고객이 말한 상품과 불만을 뽑아라. "
    f"불만은 {', '.join(ISSUES)} 중에서만 골라라."
)


def extract(text):
    response = client.messages.parse(
        model=MODEL,
        max_tokens=1024,
        system=PROMPT,
        messages=[{"role": "user", "content": text}],
        output_format=Extracted,
        # 여섯 개 중 고르기라 깊이 생각할 일이 아니다. 생각 토큰도 출력 요금이라 낮춘다
        output_config={"effort": "low"},
    )
    # 비용 계산용으로 입력, 출력 토큰 수도 같이 돌려준다
    return response.parsed_output, response.usage


def generate(system, text):
    """자료와 질문을 받아 사람에게 할 말을 만든다 (8단계 답하기)"""
    response = client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=system,
        messages=[{"role": "user", "content": text}],
    )
    return "".join(block.text for block in response.content if block.type == "text")


if __name__ == "__main__":
    result, usage = extract("급해요. 콜맨 맥스 텐트 방수가 너무 약해요. 교환 부탁드려요.")
    print(result)
    print(usage.input_tokens, usage.output_tokens)
