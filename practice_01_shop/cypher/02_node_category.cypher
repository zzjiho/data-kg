UNWIND $rows AS row
MERGE (ca:Category {id: row.id})
SET ca.name = row.name
