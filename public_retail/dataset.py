from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path

SOURCE_URL = "https://archive.ics.uci.edu/dataset/352/online+retail"
DOWNLOAD_URL = "https://archive.ics.uci.edu/static/public/352/online%2Bretail.zip"
ZIP_SHA256 = "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b"
ATTRIBUTION = "Chen, D. (2015). Online Retail [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5BW33"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
SCALE = 1_000_000
HEADERS = ("InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate", "UnitPrice", "CustomerID", "Country")


def money(units: int) -> str:
    return format(Decimal(units) / SCALE, "f")


def identifier(value) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, (int, float)):
        number = Decimal(str(value))
        if number != number.to_integral_value():
            raise ValueError("identifier must be integral")
        return str(int(number))
    return str(value).strip()


def normalize_row(row_number: int, values: tuple) -> tuple:
    invoice, stock, description, quantity, timestamp, price, customer, country = values
    invoice, stock, customer = identifier(invoice), identifier(stock), identifier(customer)
    if not invoice or not stock or not isinstance(timestamp, datetime):
        raise ValueError("missing invoice/stock or invalid date")
    quantity_number = Decimal(str(quantity))
    if quantity_number != quantity_number.to_integral_value():
        raise ValueError("quantity must be integral")
    price_units = Decimal(str(price)) * SCALE
    if not price_units.is_finite() or price_units != price_units.to_integral_value():
        raise ValueError("unit price exceeds exact six-decimal precision")
    normalized = (invoice, stock, description, int(quantity_number), timestamp.isoformat(timespec="seconds"),
                  int(price_units), customer, country)
    fingerprint = hashlib.sha256(json.dumps(normalized, ensure_ascii=False).encode()).hexdigest()
    return (row_number, *normalized, int(quantity_number) * int(price_units), int(invoice.upper().startswith("C")), fingerprint)


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE transactions (
            source_row INTEGER PRIMARY KEY, invoice_no TEXT NOT NULL, stock_code TEXT NOT NULL,
            description TEXT, quantity INTEGER NOT NULL, invoice_date TEXT NOT NULL,
            unit_price_micro_gbp INTEGER NOT NULL, customer_id TEXT, country TEXT,
            line_value_micro_gbp INTEGER NOT NULL, is_cancellation INTEGER NOT NULL,
            row_fingerprint TEXT NOT NULL
        );
    """)


def open_readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn
