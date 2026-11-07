// A. 콜맨 텐트에 자주 들어오는 불만은?
// 콜맨 텐트 상품 -> 상담 -> 불만, 불만별로 센다
MATCH (p:Product)<-[:ABOUT]-(:Ticket)-[:REPORTS]->(i:Issue)
WHERE p.brand = '콜맨' AND p.name ENDS WITH '텐트'
RETURN i.name, count(*) AS tickets
ORDER BY tickets DESC;

// B. 장민준(109)은 지금까지 뭘 불편해했나?
// OPTIONAL MATCH: 상품 선이 없는 상담도 빼지 않고 상품 칸만 비운다
MATCH (:Customer {id: 109})-[:WROTE]->(t:Ticket)-[:REPORTS]->(i:Issue)
OPTIONAL MATCH (t)-[:ABOUT]->(p:Product)
RETURN t.created_at, i.name, p.name, t.text
ORDER BY t.created_at;

// C. 방수 문제로 문의한 고객은 그다음에 뭘 샀나?
// 불만 -> 상담 -> 고객 -> 상담 뒤에 한 주문 -> 상품의 카테고리
MATCH (:Issue {name: '방수 불량'})<-[:REPORTS]-(t:Ticket)<-[:WROTE]-(c:Customer)
      -[:ORDERED]->(o:Order)-[:CONTAINS]->(:Product)-[:IN_CATEGORY]->(cat:Category)
WHERE o.ordered_at > t.created_at
RETURN cat.name, count(DISTINCT c) AS customers
ORDER BY customers DESC;
