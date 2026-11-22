// AS 마다 보증 정책대로라면 어떻게 처리해야 했는지 계산한다. 엑셀(AS) → RDB(주문) → PDF(정책, 규칙) → 상담 글(불만) 을 건넌다
MATCH (a:ASRecord)-[:ABOUT]->(p:Product)-[:IN_CATEGORY]->(cat:Category)
MATCH (a)-[:HAS_ISSUE]->(i:Issue)
MATCH (a)-[:BY_CUSTOMER]->(cu:Customer)
// 주문이 확실하면 그 주문 하나로, 후보만 있으면 후보마다 따로 판정한다
OPTIONAL MATCH (a)-[:FOR_ORDER]->(sure:Order)
OPTIONAL MATCH (a)-[:MAYBE_FOR_ORDER]->(maybe:Order)
WITH a, p, cat, i, cu, sure, collect(maybe) AS maybes
UNWIND CASE WHEN sure IS NULL THEN maybes ELSE [sure] END AS o

// 1. 받은 날은 배송 완료일 (정책 1.2)
WITH a, p, cat, i, cu, date(o.delivered_at) AS received

// 2. 판은 신고한 날이 아니라 받은 날 시행 중이던 판 (정책 1.3)
MATCH (pol:Policy) WHERE date(pol.effective_date) <= received
WITH a, p, cat, i, cu, received, pol ORDER BY pol.effective_date DESC
WITH a, p, cat, i, cu, received, collect(pol)[0] AS pol

// 3. 그 판에서 상품 종류와 불만이 맞는 규칙. 드리퍼 파손처럼 기간이 안 적혀 있으면 '공통' 규칙을 따른다
OPTIONAL MATCH (pol)<-[:IN_VERSION]-(own:WarrantyRule)-[:FOR_PRODUCT_TYPE]->(:ProductType)-[:SAME_AS]->(cat)
  WHERE (own)-[:FOR_PROBLEM]->(:Problem)-[:SAME_AS]->(i)
OPTIONAL MATCH (pol)<-[:IN_VERSION]-(common:WarrantyRule)-[:FOR_PROBLEM]->(:Problem)-[:SAME_AS]->(i)
  WHERE (common)-[:FOR_PRODUCT_TYPE]->(:ProductType {name: '공통'})
WITH a, p, i, cu, received, pol,
     CASE WHEN own.period_months IS NOT NULL OR own.period_days IS NOT NULL THEN own ELSE common END AS rule

// 4. 기간 안인지. 개월이면 받은 날부터, 날수면 받은 날을 1일째로 센다 (정책 6.1)
// 5. 같은 고객이 같은 상품, 같은 불만으로 이번까지 몇 번 신고했나 (정책 7.3)
WITH a, cu, pol, rule,
     CASE WHEN rule.period_months IS NOT NULL THEN a.reported <= received + duration({months: rule.period_months})
          ELSE duration.inDays(received, a.reported).days + 1 <= rule.period_days END AS within,
     COUNT { MATCH (cu)<-[:BY_CUSTOMER]-(x:ASRecord)-[:ABOUT]->(p), (x)-[:HAS_ISSUE]->(i)
             WHERE x.reported < a.reported OR (x.reported = a.reported AND x.as_no <= a.as_no) } AS nth
WITH a, cu, pol,
     CASE WHEN rule IS NULL THEN '규칙 없음'
          WHEN NOT within THEN '거절'
          WHEN rule.remedy CONTAINS '수리' THEN '수리'
          WHEN rule.remedy CONTAINS '구성품' THEN '구성품 발송'
          // 반복 신고 조항이 없는 판은 repeat_refund_count 가 비어 있어서 이 줄을 지나친다
          WHEN nth >= pol.repeat_refund_count THEN '환불'
          ELSE '교환' END AS should

// 후보 주문마다 결과가 같으면 그 결과로, 다르면 사람이 확인한다
WITH a, cu, collect(DISTINCT should) AS verdicts, collect(DISTINCT pol.version) AS versions
RETURN a.as_no AS as_no, cu.id AS customer_id, cu.name AS customer, a.note_kind AS note_kind,
       versions, a.decision AS decision,
       CASE WHEN size(verdicts) = 1 THEN verdicts[0] ELSE '사람 확인' END AS should
ORDER BY as_no
