"""보증 정책 PDF를 조항 단위로 잘라 Section 노드로 넣는다

실습 3은 PDF 하나를 Chunk 하나로 넣어서, 검색하면 정책 전체가 통째로 나온다.
꺼내기에서는 찾은 조각이 곧 답의 근거라서 제목(제N장, N.N, 부록)을 기준으로 자른다.

uv run python -m retrieval_kg.sections
"""
import re
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

from kg_common.runtime import connect

PDFS = Path(__file__).parents[2] / "practice_03_pdf" / "data" / "pdfs"
# 쪽마다 반복되는 머리글
HEADER = re.compile(r"^(주식회사 캠프앤쿡 보증 정책 \d{4}년판|WP-\d{4}-\d{2} · \d+쪽|고객센터 1588-0000)$")
CHAPTER = re.compile(r"^제(\d+)장 \S.*$")
CLAUSE = re.compile(r"^(\d+)\.(\d+) \S.*$")
APPENDIX = re.compile(r"^부록\. \S.*$")


def read_lines(path):
    text = "\n".join(page.extract_text() for page in PdfReader(path).pages)
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not HEADER.match(line)]


def split_sections(lines, version):
    """제목 줄에서 새 조각을 시작한다. 표지(제1장 앞)는 버린다"""
    sections, current, chapter = [], None, 0
    for line in lines:
        number = None
        # 표 칸에 '제6장 공통 기준' 같은 참조가 있어서, 장 번호가 하나씩 늘어날 때만 제목으로 본다
        if (m := CHAPTER.match(line)) and int(m[1]) == chapter + 1:
            chapter, number = int(m[1]), f"제{m[1]}장"
        elif (m := CLAUSE.match(line)) and int(m[1]) == chapter:
            number = f"{m[1]}.{m[2]}"
        elif APPENDIX.match(line):
            number = "부록"
        if number:
            current = {"id": f"{version}-{number}", "version": version, "number": number, "lines": [line]}
            sections.append(current)
        elif current:
            current["lines"].append(line)

    dup = [k for k, n in Counter(s["id"] for s in sections).items() if n > 1]
    if dup:
        raise ValueError(f"조항 번호가 겹침: {dup}")
    return [{"id": s["id"], "version": s["version"], "number": s["number"], "title": s["lines"][0],
             "text": "\n".join(s["lines"])} for s in sections]


def load(driver, version, sections):
    driver.execute_query("CREATE CONSTRAINT section_id IF NOT EXISTS FOR (s:Section) REQUIRE s.id IS UNIQUE")
    # PDF가 바뀌어 없어진 조항은 지운다
    driver.execute_query("MATCH (s:Section {version: $version}) WHERE NOT s.id IN $ids DETACH DELETE s",
                         version=version, ids=[s["id"] for s in sections])
    records = driver.execute_query("""
        UNWIND $rows AS row
        MERGE (s:Section {id: row.id})
        SET s.version = row.version, s.number = row.number, s.title = row.title, s.text = row.text
        WITH s, row
        MATCH (p:Policy {version: row.version})
        MERGE (s)-[:PART_OF]->(p)
        RETURN count(*) AS linked
    """, rows=sections).records
    if records[0]["linked"] != len(sections):
        raise RuntimeError(f"{version}판 Policy 노드를 못 찾아 {len(sections) - records[0]['linked']}개 조항을 못 이음")


def main():
    with connect() as driver:
        for path in sorted(PDFS.glob("warranty_policy_*.pdf")):
            version = re.search(r"\d{4}", path.stem)[0]
            sections = split_sections(read_lines(path), version)
            load(driver, version, sections)
            print(f"{path.name}: 조항 {len(sections)}개")
            for s in sections:
                print(f"  {s['id']:<12} {len(s['text']):>4}자  {s['title']}")


if __name__ == "__main__":
    main()
