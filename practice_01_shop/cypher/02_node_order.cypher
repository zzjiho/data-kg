UNWIND $rows AS row
MERGE (o:Order {id: row.id})
SET o.ordered_at   = row.ordered_at,
    o.status       = row.status,
    o.delivered_at = row.delivered_at,   // 취소된 주문은 null 이라 속성이 생기지 않는다
    o.tracking_no  = row.tracking_no
