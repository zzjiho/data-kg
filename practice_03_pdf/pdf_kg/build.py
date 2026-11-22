"""보증 정책과 사용설명서 PDF를 그래프에 넣는다. 순서는 kg_common/pipeline.py 에 있다

uv run python -m pdf_kg.build                                   # data/pdfs 아래 전부
uv run python -m pdf_kg.build --force data/pdfs/manual_CM-T002.pdf   # 해시가 같아도 다시
"""
from pathlib import Path

from kg_common import pipeline
from pdf_kg.sources import SOURCES

BASE_DIR = Path(__file__).parent.parent

if __name__ == "__main__":
    pipeline.main(SOURCES, data_dir=BASE_DIR / "data" / "pdfs", runs_dir=BASE_DIR / "runs")
