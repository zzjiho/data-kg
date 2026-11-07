// Product 노드와 Category노드를 IN_CATEGORY 선으로 이어서 '이 상품은 이 카테고리다'를 그래프에 남기기 위함
// row = {'id': 1, 'name': '콜맨 프로 텐트', 'category_id': 2, 'brand': '콜맨', 'price': 175000}

UNWIND $rows AS row
MATCH (p:Product {id: row.id})
MATCH (ca:Category {id: row.category_id})
MERGE (p)-[:IN_CATEGORY]->(ca)