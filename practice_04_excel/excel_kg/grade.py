"""그래프에 들어간 AS 를 answers.json 과 맞춰 본다

uv run python -m excel_kg.grade
"""
from pathlib import Path

from excel_kg.sources import SOURCES
from kg_common import grade

BASE_DIR = Path(__file__).parent.parent

if __name__ == "__main__":
    grade.main(SOURCES, runs_dir=BASE_DIR / "runs")
