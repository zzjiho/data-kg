// 상담 글 임베딩을 찾는 벡터 인덱스. 비슷한 글을 빨리 찾으려고 건다
CREATE VECTOR INDEX ticket_embedding IF NOT EXISTS
FOR (t:Ticket) ON t.embedding
OPTIONS {indexConfig: {`vector.dimensions`: 1536, `vector.similarity_function`: 'cosine'}};
