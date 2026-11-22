"""Neo4j 접속과 실행 기록"""
import json
import os
from datetime import datetime

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()


def connect():
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    return GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth)


def write_run(runs_dir, kind, record):
    runs_dir.mkdir(exist_ok=True)
    out = runs_dir / f"{kind}_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2))
    return out
