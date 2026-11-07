// Customer 노드와 Order노드를 ORDERED 선으로 이어서 '이 고객이 이 주믄을 했다'를 그래프에 남기기 위함

UNWIND $rows AS row
MATCH (c:Customer {id: row.customer_id}) // Customer노드 중에서 id가 row.customer_id인 걸 찾아서 c라고 불러라
MATCH (o:Order {id: row.id})
MERGE (c)-[:ORDERED]->(o)