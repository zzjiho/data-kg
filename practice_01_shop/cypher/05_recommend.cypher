// 김민준에게 뭘 추천할까?

MATCH (me:Customer {id: 8})-[:ORDERED]->(:Order)-[:CONTAINS]->(p:Product) // (김민준) -> 주문함 -> (주문) -> 담고있음 -> (상품)
RETURN p.name;

// 김민준과 같은 상품을 산 다른 고객 찾기
MATCH (me:Customer {id: 8})-[:ORDERED]->(:Order)-[:CONTAINS]->(p:Product)
      <-[:CONTAINS]-(:Order)<-[:ORDERED]-(other:Customer)
WHERE other <> me
RETURN count(DISTINCT other);

// 김민준과 같은 상품을 하나라도 산 고객이 산 상품 중에 김민준이 아직 안 산 것
MATCH (me:Customer {id: 8})-[:ORDERED]->(:Order)-[:CONTAINS]->(p:Product)
      <-[:CONTAINS]-(:Order)<-[:ORDERED]-(other:Customer)
      -[:ORDERED]->(:Order)-[:CONTAINS]->(rec:Product)
WHERE other <> me
  AND NOT (me)-[:ORDERED]->(:Order)-[:CONTAINS]->(rec)
RETURN rec.name, count(DISTINCT other) AS score
ORDER BY score DESC
LIMIT 5;

// B. 주문 기준 추천 + 많이 팔린 상품 점수 깎기(lift)
MATCH (me:Customer {id: 8})-[:ORDERED]->(:Order)-[:CONTAINS]->(p:Product)
MATCH (p)<-[:CONTAINS]-(o:Order)
WITH me, p, collect(o) AS p_orders
UNWIND p_orders AS o
MATCH (o)-[:CONTAINS]->(rec:Product)-[:IN_CATEGORY]->(c:Category)
WHERE rec <> p AND NOT (me)-[:ORDERED]->(:Order)-[:CONTAINS]->(rec)
WITH p, size(p_orders) AS n_p, rec, c, count(DISTINCT o) AS co
WHERE co >= 2
MATCH (rec)<-[:CONTAINS]-(ro:Order)
WITH p, n_p, rec, c, co, count(DISTINCT ro) AS pop
WITH rec, c, max(1000.0 * co / (n_p * pop)) AS lift, collect(p.name)[0] AS via
RETURN c.name, rec.name, via, round(lift, 2) AS lift
ORDER BY lift DESC
LIMIT 5;

// C. 20대가 많이 사는 상품은? (고객 속성으로 거르고 카테고리까지)
MATCH (:Customer {age_group: '20대'})-[:ORDERED]->(o:Order)-[:CONTAINS]->(:Product)-[:IN_CATEGORY]->(cat:Category)
RETURN cat.name, count(DISTINCT o) AS orders
ORDER BY orders DESC;
