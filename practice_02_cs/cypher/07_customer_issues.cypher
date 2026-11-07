// 질문 B를 다른 고객에게도 쓸 수 있게 고객 id를 $customer_id로 받는다
MATCH (c:Customer {id: $customer_id})-[:WROTE]->(t:Ticket)-[:REPORTS]->(i:Issue)
OPTIONAL MATCH (t)-[:ABOUT]->(p:Product)
RETURN c.name AS customer, t.created_at AS created_at, i.name AS issue, p.name AS product, t.text AS text
ORDER BY t.created_at;
