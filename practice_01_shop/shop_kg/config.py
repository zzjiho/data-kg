"""접속 정보를 .env에서 읽는다"""
import os

from dotenv import load_dotenv

load_dotenv()

PG_DSN = (
    f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} "
    f"user={os.environ['PG_USER']} password={os.environ['PG_PASSWORD']} "
    f"dbname={os.environ['PG_DB']}"
)
NEO4J_URI = os.environ["NEO4J_URI"]
NEO4J_AUTH = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
