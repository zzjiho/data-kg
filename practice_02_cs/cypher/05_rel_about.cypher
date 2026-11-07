// 상품과 잇기 (LLM 결과에서)

// LLM이 뽑은 상품 이름과 정확히 같은 상품 노드에만 잇는다
// "콜맨 텐트"처럼 그런 이름의 상품이 없으면 MATCH가 못 찾아서 선을 긋지 않는다

UNWIND $rows AS row
MATCH (t:Ticket {id: row.id})
MATCH (p:Product {name: row.product})
MERGE (t)-[:ABOUT]->(p);
