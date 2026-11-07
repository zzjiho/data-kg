// A. 텐트를 산 사람은 그 밖에 뭘 같이 샀을까?

// 앞에서부터, 노드와 선을 하나씩 끊어서 읽기
// (:Category {name: '텐트'})   텐트 카테고리에서
// <-[:IN_CATEGORY]-           IN_CATEGORY 선을 거꾸로 타고
// (p:Product)                 상품으로 가고 (p)
// <-[:CONTAINS]-              CONTAINS 선을 거꾸로 타고
// (o:Order)                   주문으로 감 (o)

MATCH (:Category {name: '텐트'})<-[:IN_CATEGORY]-(p:Product)<-[:CONTAINS]-(o:Order)
RETURN count(DISTINCT o);

MATCH path = (:Category {name: '텐트'})<-[:IN_CATEGORY]-(:Product)<-[:CONTAINS]-(o:Order)
RETURN path
LIMIT 10;


// 텐트 주문에 같이 든 상품을 세보기
MATCH (:Category {name: '텐트'})<-[:IN_CATEGORY]-(:Product)<-[:CONTAINS]-(o:Order) // 텐트 카테고리에 속한 상품인데 이제 주문에 포함된..
      -[:CONTAINS]->(other:Product)-[:IN_CATEGORY]->(c:Category)
WHERE c.name <> '텐트'
RETURN c.name, count(DISTINCT o) AS orders
ORDER BY orders DESC;