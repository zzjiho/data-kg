UNWIND $rows AS row
MERGE (o:Order {id: row.id})
SET o.ordered_at = row.ordered_at,
    o.status     = row.status
