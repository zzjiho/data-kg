// MERGE를 써서 노드를 넣을 때 두 가지 문제가 발생 할 수 있다.
// 1. 중복 - 실수로 적재를 두 번 돌리거나 동시에 돌리면 같은 노드가 두 개 생길 수 있다. RDB의 pk처럼 'id는 하나뿐'이라고 막아둬야 한다.
// 2. 속도 - 제약 조건을 걸면 id로 찾는 인덱스가 같이 생김. 이게 없으면 MERGE할 때마다 노드를 전부 훑어서 느려짐
// 그래서 노드를 넣기 전에 먼저 건다.

// customer_id - 이 제약 조건의 이름(아무거나 지어도 됨)
// IF NOT EXISTS - 이미 있으면 넘어감. 여러번 돌려도 안전
// FOR (c:Customer) - Customer 노드에 대해서
// REQUIRE c.id IS UNIQUE - id가 겹치면 안 된다

CREATE CONSTRAINT customer_id IF NOT EXISTS
FOR (c:Customer) REQUIRE c.id IS UNIQUE;

CREATE CONSTRAINT order_id IF NOT EXISTS
FOR (o:Order) REQUIRE o.id IS UNIQUE;

CREATE CONSTRAINT product_id IF NOT EXISTS
FOR (p:Product) REQUIRE p.id IS UNIQUE;

CREATE CONSTRAINT category_id IF NOT EXISTS
FOR (c:Category) REQUIRE c.id IS UNIQUE;

// 실습 4에서 덧붙인 열. 회원 ID와 모델 번호는 겹치면 안 되고, 전화번호는 AS 링킹에서 고객을 찾는 열쇠라 인덱스를 건다
CREATE CONSTRAINT customer_member_id IF NOT EXISTS
FOR (c:Customer) REQUIRE c.member_id IS UNIQUE;

CREATE CONSTRAINT product_model_no IF NOT EXISTS
FOR (p:Product) REQUIRE p.model_no IS UNIQUE;

CREATE INDEX customer_phone IF NOT EXISTS
FOR (c:Customer) ON (c.phone);
