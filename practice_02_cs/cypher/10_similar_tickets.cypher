// 벡터 RAG: 새 문의와 임베딩이 가장 비슷한 상담 글 k개를 찾는다
CALL db.index.vector.queryNodes('ticket_embedding', $k, $embedding) YIELD node, score
MATCH (c:Customer)-[:WROTE]->(node)
RETURN c.name AS customer, node.created_at AS created_at, node.text AS text, score
ORDER BY score DESC;
