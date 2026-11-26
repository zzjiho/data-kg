"""그래프 추출에 쓰는 LLM 과 임베딩. 호출마다 토큰을 세어 비용을 낸다"""
from neo4j_graphrag.embeddings import OpenAIEmbeddings
from neo4j_graphrag.llm import AnthropicLLM
from neo4j_graphrag.llm.types import ToolCall, ToolCallResponse
from neo4j_graphrag.message_history import MessageHistory

MODEL = "claude-haiku-5-5"
# LLM as judge 는 답을 쓰는 모델과 다른, 더 강한 모델로 둔다. 같은 모델이면 자기 답을 후하게 채점할 수 있다
JUDGE_MODEL = "claude-sonnet-5-5"
# 100만 토큰당 달러. Haiku 는 프롬프트 10만 토큰 이하 기준 (platform.claude.com 가격표, 2026-11)
PRICE = {"claude-haiku-5-5": {"input": 0.10, "output": 0.50},
         "claude-sonnet-5-5": {"input": 2.00, "output": 10.00}}
# 라이브러리가 응답 첫 블록을 글자로 가정해서, 생각 블록이 먼저 오지 않게 끈다. 끄는 값이 모델마다 다르다
THINKING_OFF = {"claude-haiku-5-5": {"type": "disabled"}, "claude-sonnet-5-5": {"type": "between_tools"}}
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

    def invoke_with_tools(self, input, tools, message_history=None, system_instruction=None):
        """tool calling: 도구 목록을 주면 LLM이 부를 도구와 인자를 고른다. 라이브러리의 AnthropicLLM에는 없어서 직접 넣는다"""
        if isinstance(message_history, MessageHistory):
            message_history = message_history.messages
        response = self.client.messages.create(
            model=self.model_name,
            system=system_instruction or self.anthropic.omit,
            messages=self.get_messages(input, message_history),
            tools=[{"name": t.get_name(), "description": t.get_description(), "input_schema": t.get_parameters()}
                   for t in tools],
            **self.model_params,
        )
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        return ToolCallResponse(
            tool_calls=[ToolCall(name=b.name, arguments=b.input) for b in response.content if b.type == "tool_use"],
            content="".join(b.text for b in response.content if b.type == "text") or None,
        )


def make_llm(model=MODEL):
    return MeteredAnthropicLLM(model_name=model, model_params={"max_tokens": 8000, "thinking": THINKING_OFF[model]})


def make_embedder():
    return OpenAIEmbeddings(model="text-embedding-3-small")


def cost(input_tokens, output_tokens, model=MODEL):
    price = PRICE[model]
    usd = (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000
    return {"usd": round(usd, 4), "krw": round(usd * KRW_PER_USD, 1)}
