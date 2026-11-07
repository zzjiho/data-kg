"""상담 글 하나에서 상품과 불만을 LLM으로 뽑는다"""
from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

load_dotenv()

MODEL = "gpt-6-luna"
client = OpenAI()


class Extracted(BaseModel):
    product: str  # 글에 적힌 상품
    issue: str    # 고객의 불만


ISSUES = ["방수 불량", "지퍼 고장", "코팅 벗겨짐", "배송 지연", "구성품 누락", "파손"]

PROMPT = (
    "쇼핑몰 상담 글에서 고객이 말한 상품과 불만을 뽑아라. "
    f"불만은 {', '.join(ISSUES)} 중에서만 골라라."
)


def extract(text):
    response = client.responses.parse(
        model=MODEL,
        instructions=PROMPT,
        input=text,
        text_format=Extracted,
    )
    # 비용 계산용으로 입력, 출력 토큰 수도 같이 돌려준다
    return response.output_parsed, response.usage


if __name__ == "__main__":
    result, usage = extract("급해요. 콜맨 맥스 텐트 방수가 너무 약해요. 교환 부탁드려요.")
    print(result)
    print(usage.input_tokens, usage.output_tokens)