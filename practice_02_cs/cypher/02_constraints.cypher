// 실습 1의 01_constraints.cypher와 같은 이유로, 노드를 넣기 전에 먼저 건다.
// 1. 중복 - 적재를 두 번 돌려도 같은 상담, 같은 불만 노드가 두 개 생기지 않게 막는다
// 2. 속도 - MERGE가 id, name으로 노드를 찾을 때 인덱스를 탄다

// 상담은 tickets.id로 하나를 구분한다
CREATE CONSTRAINT ticket_id IF NOT EXISTS
FOR (t:Ticket) REQUIRE t.id IS UNIQUE;

// 불만은 id가 없어서 이름으로 구분한다. "방수 불량"은 하나뿐이어야 한다
CREATE CONSTRAINT issue_name IF NOT EXISTS
FOR (i:Issue) REQUIRE i.name IS UNIQUE;
