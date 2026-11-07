// 파이썬이 만든 임베딩을 상담 노드의 속성으로 넣는다
UNWIND $rows AS row
MATCH (t:Ticket {id: row.id})
SET t.embedding = row.embedding;
