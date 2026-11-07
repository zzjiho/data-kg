// 장민준(109)이 산 상품을 최근에 산 것부터
MATCH (me:Customer {id: 109})-[:ORDERED]->(o:Order)-[:CONTAINS]->(p:Product)
RETURN p.name, o.ordered_at
ORDER BY o.ordered_at DESC;
