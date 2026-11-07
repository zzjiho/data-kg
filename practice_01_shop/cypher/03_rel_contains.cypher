// Order 노드와 Product 노드를 CONTAINS 선으로 이어서 '이 주문에 이 상품이 들었다'를 남김
// order_items는 노드가 아니라 관계라서, 수량과 단가는 선의 속성으로 넣음

UNWIND $rows AS row
MATCH (o:Order {id: row.order_id})
MATCH (p:Product {id: row.product_id})
MERGE (o)-[r:CONTAINS]->(p)
SET r.quantity = row.quantity,
    r.price    = row.price
