// UNWIND: 리스트를 풀어서 한 줄씩 꺼내는 명령

UNWIND $rows AS row                 // 파이썬이 넘긴 행을 하나씩 꺼내 row라고 부름
MERGE (c:Customer {id: row.id})     // id로 Customer 노드를 찾고, 없으면 새로 만듦
SET c.name      = row.name,
    c.gender    = row.gender,
    c.age_group = row.age_group,
    c.city      = row.city,
    c.joined_at = row.joined_at,
    c.member_id = row.member_id,    // 여기부터 4개는 실습 4에서 덧붙인 본인 확인 정보 (03_enrich.sql)
    c.phone     = row.phone,
    c.email     = row.email,
    c.address   = row.address
