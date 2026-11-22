UNWIND $rows AS row
MERGE (p:Product {id: row.id})
SET p.name     = row.name,
    p.brand    = row.brand,
    p.price    = row.price,
    p.sku      = row.sku,
    p.model_no = row.model_no
