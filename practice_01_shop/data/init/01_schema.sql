-- 쇼핑몰 주문 테이블 5개

CREATE TABLE categories (
    id        INT PRIMARY KEY,
    name      TEXT NOT NULL,
    parent_id INT REFERENCES categories (id)  -- 대분류면 NULL
);

CREATE TABLE products (
    id          INT PRIMARY KEY,
    name        TEXT NOT NULL,
    category_id INT NOT NULL REFERENCES categories (id),  -- 소분류
    brand       TEXT NOT NULL,
    price       INT NOT NULL
);

CREATE TABLE customers (
    id        INT PRIMARY KEY,
    name      TEXT NOT NULL,
    gender    TEXT NOT NULL,  -- M, F
    age_group TEXT NOT NULL,  -- 20대, 30대, 40대, 50대
    city      TEXT NOT NULL,
    joined_at DATE NOT NULL
);

CREATE TABLE orders (
    id          INT PRIMARY KEY,
    customer_id INT NOT NULL REFERENCES customers (id),
    ordered_at  TIMESTAMP NOT NULL,
    status      TEXT NOT NULL  -- delivered, cancelled, refunded
);

CREATE TABLE order_items (
    order_id   INT NOT NULL REFERENCES orders (id),
    product_id INT NOT NULL REFERENCES products (id),
    quantity   INT NOT NULL,
    price      INT NOT NULL,  -- 주문 당시 단가
    PRIMARY KEY (order_id, product_id)
);
