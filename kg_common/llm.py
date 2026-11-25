"""그래프 추출에 쓰는 LLM 과 임베딩. 호출마다 토큰을 세어 비용을 낸다"""
from neo4j_graphrag.embeddings import OpenAIEmbeddings
from neo4j_graphrag.llm import AnthropicLLM

MODEL = "claude-haiku-5-5"
# 100만 토큰당 달러. 프롬프트 10만 토큰 이하 기준 (platform.claude.com 가격표, 2026-11)
PRICE = {"input": 0.10, "output": 0.50}
KRW_PER_USD = 1400


class MeteredAnthropicLLM(AnthropicLLM):
    """호출마다 토큰 수를 더해 둔다"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.input_tokens = 0
        self.output_tokens = 0

    def _count(self, response):
        if response.usage:
            self.input_tokens += response.usage.request_tokens or 0
            self.output_tokens += response.usage.response_tokens or 0
        return response

    async def ainvoke(self, *args, **kwargs):
        return self._count(await super().ainvoke(*args, **kwargs))

    # 검색기(Text2Cypher 등)는 동기 호출을 쓴다
    def invoke(self, *args, **kwargs):
        return self._count(super().invoke(*args, **kwargs))


def make_llm():
    return MeteredAnthropicLLM(
        model_name=MODEL,
        # 라이브러리가 응답 첫 블록을 글자로 가정해서, 생각 블록이 먼저 오지 않게 끈다
        model_params={"max_tokens": 8000, "thinking": {"type": "disabled"}},
    )


def make_embedder():
    return OpenAIEmbeddings(model="text-embedding-3-small")


def cost(input_tokens, output_tokens):
    usd = (input_tokens * PRICE["input"] + output_tokens * PRICE["output"]) / 1_000_000
    return {"usd": round(usd, 4), "krw": round(usd * KRW_PER_USD, 1)}
