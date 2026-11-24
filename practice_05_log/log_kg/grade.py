"""그래프에 들어간 결제, 환불, 실패한 시도와 AS 환불 연결을 answers.json 과 맞춰 본다

uv run python -m log_kg.grade
"""
from pathlib import Path

from kg_common import grade
from log_kg.sources import SOURCES

BASE_DIR = Path(__file__).parent.parent

if __name__ == "__main__":
    grade.main(SOURCES, runs_dir=BASE_DIR / "runs")
