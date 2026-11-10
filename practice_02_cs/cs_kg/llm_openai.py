"""llm.py의 뽑기를 OpenAI로 한다. 같은 채점으로 비교하려고 따로 둔다. 임베딩도 여기서 쓴다"""
from dotenv import load_dotenv
from openai import OpenAI

from cs_kg.llm import PROMPT, Extracted

load_dotenv()

MODEL = "gpt-6-luna"
client = OpenAI()


def extract(text):
    response = client.responses.parse(
        model=MODEL,
        instructions=PROMPT,
        input=text,
        text_format=Extracted,
    )
    return response.output_parsed, response.usage
