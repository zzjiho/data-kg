// 불만과 잇기 (LLM 결과에서)
// LLM이 뽑은 불만으로 불만 노드를 만들고 상담과 잇는다
// 불만을 못 고른 상담(빈 값)은 건너뛴다

UNWIND $rows AS row
WITH row WHERE row.issue <> ''
MATCH (t:Ticket {id: row.id})
MERGE (i:Issue {name: row.issue})
MERGE (t)-[:REPORTS]->(i);
