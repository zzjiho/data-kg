// 소분류 Category와 대분류 Category를 PARENT 선으로 이음 (예: 텐트 -> 캠핑)
// 대분류는 parent_id가 null이라 건너뜀

UNWIND $rows AS row
WITH row WHERE row.parent_id IS NOT NULL
MATCH (child:Category {id: row.id})
MATCH (parent:Category {id: row.parent_id})
MERGE (child)-[:PARENT]->(parent)
