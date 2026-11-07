// GraphRAG: 이 상품에 이 불만으로 들어온 상담을 전부 센다
MATCH (:Product {name: $product})<-[:ABOUT]-(t:Ticket)-[:REPORTS]->(:Issue {name: $issue})
RETURN count(t) AS tickets;
