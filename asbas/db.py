"""SQLite persistence layer for ASBAS.

A single SQLite file keeps Phase 1 deployable anywhere without extra infra.
Schema can later be migrated to PostgreSQL without touching call sites because
every module talks to the DB through the helpers in this file.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

DB_PATH = os.environ.get("ASBAS_DB_PATH", "asbas.db")

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT,
    phone           TEXT UNIQUE,
    telegram_id     INTEGER UNIQUE,
    instagram       TEXT,
    email           TEXT,
    tag             TEXT DEFAULT 'prospek',      -- prospek | closing | repeat | cold
    lead_score      INTEGER DEFAULT 0,           -- 0-100
    language        TEXT DEFAULT 'id',
    notes           TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_customers_tag        ON customers(tag);
CREATE INDEX IF NOT EXISTS idx_customers_lead_score ON customers(lead_score);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id     INTEGER NOT NULL,
    channel         TEXT NOT NULL,               -- telegram | whatsapp | instagram | tiktok | web
    direction       TEXT NOT NULL,               -- in | out
    content         TEXT NOT NULL,
    intent          TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_messages_customer ON messages(customer_id);
CREATE INDEX IF NOT EXISTS idx_messages_created  ON messages(created_at);

CREATE TABLE IF NOT EXISTS products (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sku             TEXT UNIQUE,
    name            TEXT NOT NULL,
    category        TEXT,
    description     TEXT,
    price           REAL NOT NULL DEFAULT 0,
    currency        TEXT DEFAULT 'IDR',
    active          INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id     INTEGER NOT NULL,
    product_id      INTEGER,
    product_name    TEXT,
    amount          REAL NOT NULL DEFAULT 0,
    currency        TEXT DEFAULT 'IDR',
    status          TEXT DEFAULT 'pending',      -- pending | paid | cancelled | refunded
    payment_method  TEXT,
    payment_ref     TEXT,
    note            TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    paid_at         TEXT,
    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE,
    FOREIGN KEY(product_id)  REFERENCES products(id)  ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_status   ON orders(status);

CREATE TABLE IF NOT EXISTS tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        INTEGER,
    title           TEXT NOT NULL,
    description     TEXT,
    assignee        TEXT,
    priority        TEXT DEFAULT 'normal',       -- urgent | high | normal | low
    status          TEXT DEFAULT 'pending',      -- pending | in_progress | done | cancelled
    deadline        TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now')),
    FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_status   ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_assignee ON tasks(assignee);

CREATE TABLE IF NOT EXISTS broadcasts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT,
    message         TEXT NOT NULL,
    channel         TEXT NOT NULL,
    segment         TEXT,                        -- SQL-like segment identifier
    sent_count      INTEGER DEFAULT 0,
    failed_count    INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    actor           TEXT,
    action          TEXT NOT NULL,
    entity          TEXT,
    entity_id       INTEGER,
    details         TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Yield a thread-safe SQLite connection with row-as-dict access."""
    with _lock:
        conn = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    """Create tables if they do not exist. Idempotent."""
    with connect() as conn:
        conn.executescript(SCHEMA)


def audit(actor: str, action: str, entity: str = "", entity_id: int = 0, details: str = "") -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity, entity_id, details) "
            "VALUES (?, ?, ?, ?, ?)",
            (actor, action, entity, entity_id, details),
        )
