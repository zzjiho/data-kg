"""Postgres에서 테이블 행을 읽는다"""
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from shop_kg.config import PG_DSN


def fetch_table(table):
    query = sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
    with psycopg.connect(PG_DSN, row_factory=dict_row) as conn:
        return conn.execute(query).fetchall()
