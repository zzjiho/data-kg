"""AS 처리 내역 엑셀을 그래프에 넣는다. 순서는 kg_common/pipeline.py 에 있다

uv run python -m excel_kg.build            # data/excel 아래 전부
uv run python -m excel_kg.build --force    # 해시가 같아도 다시
"""
from pathlib import Path

from excel_kg.sources import SOURCES
from kg_common import pipeline

BASE_DIR = Path(__file__).parent.parent

if __name__ == "__main__":
    pipeline.main(SOURCES, data_dir=BASE_DIR / "data" / "excel", runs_dir=BASE_DIR / "runs")
