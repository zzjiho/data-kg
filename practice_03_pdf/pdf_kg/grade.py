"""그래프에 들어간 보증 규칙과 텐트 사양을 answers.json 과 맞춰 본다

uv run python -m pdf_kg.grade
"""
from pathlib import Path

from kg_common import grade
from pdf_kg.sources import SOURCES

BASE_DIR = Path(__file__).parent.parent

if __name__ == "__main__":
    grade.main(SOURCES, runs_dir=BASE_DIR / "runs")
