-- 데이터가 잘 들어갔는지, 심은 패턴이 보이는지 확인하는 쿼리

-- 테이블별 행 수
SELECT 'categories' AS t, count(*) FROM categories
UNION ALL SELECT 'products', count(*) FROM products
UNION ALL SELECT 'customers', count(*) FROM customers
UNION ALL SELECT 'orders', count(*) FROM orders
UNION ALL SELECT 'order_items', count(*) FROM order_items;

-- 패턴 1: 텐트가 든 주문 중 랜턴도 든 비율 (약 60%)
WITH sub AS (
    SELECT oi.order_id, c.name AS sub
    FROM order_items oi
    JOIN products p ON p.id = oi.product_id
    JOIN categories c ON c.id = p.category_id
)
SELECT count(DISTINCT t.order_id) AS tent_orders,
       count(DISTINCT l.order_id) AS with_lantern,
       round(100.0 * count(DISTINCT l.order_id) / count(DISTINCT t.order_id)) AS pct
FROM sub t
LEFT JOIN sub l ON l.order_id = t.order_id AND l.sub = '랜턴'
WHERE t.sub = '텐트';

-- 패턴 2: 나이대별 캡슐이 든 주문 비율 (20대가 눈에 띄게 높음)
SELECT cu.age_group,
       count(DISTINCT o.id) AS orders,
       count(DISTINCT o.id) FILTER (WHERE c.name = '캡슐') AS capsule_orders,
       round(100.0 * count(DISTINCT o.id) FILTER (WHERE c.name = '캡슐') / count(DISTINCT o.id)) AS pct
FROM orders o
JOIN customers cu ON cu.id = o.customer_id
JOIN order_items oi ON oi.order_id = o.id
JOIN products p ON p.id = oi.product_id
JOIN categories c ON c.id = p.category_id
GROUP BY cu.age_group
ORDER BY cu.age_group;

-- 패턴 3: 원두가 든 주문 중 드리퍼도 든 비율 (약 50%)
WITH sub AS (
    SELECT oi.order_id, c.name AS sub
    FROM order_items oi
    JOIN products p ON p.id = oi.product_id
    JOIN categories c ON c.id = p.category_id
)
SELECT count(DISTINCT b.order_id) AS bean_orders,
       count(DISTINCT d.order_id) AS with_dripper,
       round(100.0 * count(DISTINCT d.order_id) / count(DISTINCT b.order_id)) AS pct
FROM sub b
LEFT JOIN sub d ON d.order_id = b.order_id AND d.sub = '드리퍼'
WHERE b.sub = '원두';
