"""새 데이터 소스가 채우는 틀. 뽑는 방법, schema, 잇는 쿼리, 정답만 소스마다 다르다"""
import copy
import hashlib
import json
from pathlib import Path

from neo4j_graphrag.experimental.pipeline.kg_builder import SimpleKGPipeline

from kg_common.llm import MODEL


class Source:
    """파일 이름이 name 으로 시작하는 데이터 하나"""

    name = ""
    # 이 소스의 노드를 기존 그래프에 잇는 쿼리. MERGE 라 매번 돌려도 같고, 이은 개수를 linked 로 돌려준다
    links: dict[str, str] = {}
    # 같이 읽어야 하는 옆 파일 이름. 따로 넣지 않고, 이 파일이 바뀌어도 본 파일을 다시 넣는다
    companions: list[str] = []

    def matches(self, path):
        return path.name.startswith(self.name)

    def fingerprint(self):
        """파일 말고도 결과를 바꾸는 설정. 바뀌면 파일이 그대로여도 다시 넣는다"""
        return ""

    def relink(self, driver):
        """기존 그래프에 잇는다. 상대 노드가 다른 실습에서 지워졌다 다시 생길 수 있어서 빌드할 때마다 돈다"""
        return {name: driver.execute_query(query).records[0]["linked"] for name, query in self.links.items()}

    async def load(self, path, ctx):
        """그래프에 넣는다. dict 를 돌려주면 실행 기록에 같이 남는다 (예: 고치지 못한 행)"""
        raise NotImplementedError

    def expected(self):
        """채점 정답 {열쇠: 값}"""
        return {}

    def actual(self, driver):
        """그래프에서 꺼낸 [(열쇠, 값)]"""
        # dict 로 받으면 같은 열쇠가 두 번 뽑혀도 하나로 덮여서 중복을 못 센다
        return []

    def describe(self, key):
        return str(key)

    def group(self, key):
        """점수를 나눠 볼 묶음. 예: 보증 정책의 판"""
        return None


class PdfSource(Source):
    """neo4j-graphrag 로 PDF 를 읽고 schema 대로 뽑는다"""

    schema: dict = {}

    def fingerprint(self):
        return json.dumps(self.schema, ensure_ascii=False, sort_keys=True) + MODEL

    async def load(self, path, ctx):
        pipeline = SimpleKGPipeline(
            llm=ctx.llm, driver=ctx.driver, embedder=ctx.embedder, from_file=True,
            # 라이브러리가 넘긴 dict 안의 patterns 를 자기 객체로 바꿔 놓아, 다음 파일의 해시가 깨지지 않게 복사본을 준다
            schema=copy.deepcopy(self.schema),
            # 기본값 IGNORE 는 추출에 실패한 청크를 조용히 건너뛰어서, 규칙이 빠져도 알 수 없다
            on_error="RAISE",
        )
        await pipeline.run_async(file_path=str(path), document_metadata={"source": path.name, "doc_type": self.name})


class TableSource(Source):
    """엑셀, CSV 처럼 LLM 없이 코드로 정리하고 이어서 넣는 소스. 청크 없이 노드를 문서에 바로 붙인다"""

    # 결과를 바꾸는 코드 파일. 사전이나 링킹 규칙을 고치면 데이터 파일이 같아도 다시 넣어야 한다
    code_files: list = []

    def fingerprint(self):
        h = hashlib.sha256()
        for f in self.code_files:
            h.update(Path(f).read_bytes())
        return h.hexdigest()

    def write_nodes(self, driver, path, label, key, rows):
        """[{key, props}] 를 노드로 만들고 문서에 붙인다"""
        driver.execute_query(f"""
            MATCH (d:Document {{source: $source}})
            UNWIND $rows AS row
            MERGE (n:{label} {{{key}: row.key}})
            SET n += row.props
            MERGE (n)-[:FROM_DOCUMENT]->(d)
        """, source=path.name, rows=rows)
        return len(rows)

    def create_document(self, driver, path):
        # 다시 넣을 때 pipeline.delete_document 가 이 문서에 붙은 노드만 골라 지운다
        driver.execute_query("MERGE (d:Document {source: $source}) SET d.doc_type = $doc_type, d.path = $path",
                             source=path.name, doc_type=self.name, path=str(path))

    def connect(self, driver, start, rel, end, pairs):
        """[{from, to, by}] 를 (start)-[rel {by}]->(end) 로 잇는다. 대상 노드가 없어 못 이은 게 있으면 멈춘다"""
        (start_label, start_key), (end_label, end_key) = start, end
        linked = driver.execute_query(f"""
            UNWIND $pairs AS p
            MATCH (a:{start_label} {{{start_key}: p.from}})
            MATCH (b:{end_label} {{{end_key}: p.to}})
            MERGE (a)-[r:{rel}]->(b)
            SET r.by = p.by
            RETURN count(r) AS n
        """, pairs=pairs).records[0]["n"]
        if linked != len(pairs):
            raise RuntimeError(f"{rel}: {len(pairs)}개 중 {linked}개만 이었다. 그래프에 없는 {end_label} 이 있다")
        return linked
