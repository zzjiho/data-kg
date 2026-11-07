// 상담 노드 + 고객과 잇기 (Postgres 원본에서)
// 상담 노드를 만들고, 쓴 고객과 잇는다. 고객은 tickets.customer_id(FK)로 찾는다

UNWIND $rows AS row
MERGE (t:Ticket {id: row.id})
SET t.created_at = row.created_at, t.text = row.text
WITH t, row
MATCH (c:Customer {id: row.customer_id})
MERGE (c)-[:WROTE]->(t);
