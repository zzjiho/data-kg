"""결제 서버 로그와 PG 웹훅을 그래프에 넣는다. 순서는 kg_common/pipeline.py 에 있다

uv run python -m log_kg.build            # data/logs 아래 전부
uv run python -m log_kg.build --force    # 해시가 같아도 다시
"""
from pathlib import Path

from kg_common import pipeline
from log_kg.sources import SOURCES

BASE_DIR = Path(__file__).parent.parent

if __name__ == "__main__":
    pipeline.main(SOURCES, data_dir=BASE_DIR / "data" / "logs", runs_dir=BASE_DIR / "runs")
