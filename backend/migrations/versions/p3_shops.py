"""Переход с P2. Старые таблицы остаются до окончания копирования."""

from alembic import op
from sqlalchemy import inspect

revision = "p3_shops"
down_revision = "cee566d5d479"
OLD = (
    "links",
    "movements",
    "batches",
    "products",
    "history",
    "events",
    "settings",
    "scenarios",
)


def upgrade():
    db = op.get_bind()
    # SQLite не начинает транзакцию при первом DDL в legacy transaction mode.
    if not db.connection.driver_connection.in_transaction:
        db.exec_driver_sql("BEGIN IMMEDIATE")
    fields = {}
    for table in OLD:
        fields[table] = [c["name"] for c in inspect(db).get_columns(table)]
        op.rename_table(table, "p2_" + table)

    op.execute("""CREATE TABLE settings (
	id INTEGER NOT NULL,
	"plan" JSON NOT NULL,
	pricing_mode VARCHAR NOT NULL,
	ledger_ready BOOLEAN,
	PRIMARY KEY (id)
)""")
    op.execute("""CREATE TABLE shops (
	id INTEGER NOT NULL,
	name VARCHAR NOT NULL,
	address VARCHAR NOT NULL,
	slug VARCHAR NOT NULL,
	login VARCHAR,
	password_hash VARCHAR,
	revision INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (slug),
	UNIQUE (login)
)""")
    op.execute("""CREATE TABLE access (
	digest VARCHAR NOT NULL,
	store_id INTEGER NOT NULL,
	csrf VARCHAR NOT NULL,
	expires INTEGER NOT NULL,
	PRIMARY KEY (digest),
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE events (
	id INTEGER NOT NULL,
	message VARCHAR NOT NULL,
	at DATETIME NOT NULL,
	store_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE history (
	store_id INTEGER NOT NULL,
	day DATE NOT NULL,
	price INTEGER NOT NULL,
	base INTEGER NOT NULL,
	batches INTEGER NOT NULL,
	expiring INTEGER NOT NULL,
	savings INTEGER NOT NULL,
	avoided INTEGER NOT NULL,
	PRIMARY KEY (store_id, day),
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE products (
	id INTEGER NOT NULL,
	name VARCHAR NOT NULL,
	producer VARCHAR NOT NULL,
	pack VARCHAR,
	category VARCHAR NOT NULL,
	gtin VARCHAR NOT NULL,
	store_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (store_id, gtin),
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE receipts (
	id VARCHAR NOT NULL,
	store_id INTEGER NOT NULL,
	owner VARCHAR NOT NULL,
	revision INTEGER NOT NULL,
	expires INTEGER NOT NULL,
	rows JSON NOT NULL,
	result JSON,
	PRIMARY KEY (id),
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE scenarios (
	id INTEGER NOT NULL,
	name VARCHAR NOT NULL,
	experiment JSON NOT NULL,
	store_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE batches (
	lot VARCHAR,
	source VARCHAR,
	id INTEGER NOT NULL,
	product_id INTEGER NOT NULL,
	made DATE NOT NULL,
	expires DATE NOT NULL,
	base INTEGER NOT NULL,
	cost INTEGER NOT NULL,
	quantity INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (product_id, lot),
	FOREIGN KEY(product_id) REFERENCES products (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE TABLE links (
	expires DATE,
	code VARCHAR NOT NULL,
	batch_id INTEGER NOT NULL,
	store_id INTEGER NOT NULL,
	PRIMARY KEY (code),
	FOREIGN KEY(batch_id) REFERENCES batches (id) ON DELETE CASCADE,
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute("""CREATE TABLE movements (
	id INTEGER NOT NULL,
	day DATE NOT NULL,
	kind VARCHAR NOT NULL,
	batch_id INTEGER,
	lot VARCHAR NOT NULL,
	gtin VARCHAR NOT NULL,
	quantity INTEGER NOT NULL,
	base INTEGER NOT NULL,
	cashback INTEGER NOT NULL,
	cost INTEGER,
	terms JSON NOT NULL,
	store_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(batch_id) REFERENCES batches (id) ON DELETE SET NULL,
	FOREIGN KEY(store_id) REFERENCES shops (id)
)""")
    op.execute(
        "INSERT INTO shops(id,name,address,slug,revision) VALUES(1,'Демомагазин','Локальный пример','demo',0)"
    )
    for table in reversed(OLD):
        names = ",".join(fields[table])
        col, expr = (
            ("pricing_mode", "'rules'")
            if table == "settings"
            else ("store_id", "1")
            if table != "batches"
            else ("lot", "NULL")
        )
        db.exec_driver_sql(
            f"INSERT INTO {table}({names},{col}) SELECT {names},{expr} FROM p2_{table}"
        )
    for table in OLD:
        op.drop_table("p2_" + table)

    op.execute("CREATE INDEX ix_events_store_id ON events (store_id)")
    op.execute("CREATE INDEX ix_products_store_id ON products (store_id)")
    op.execute("CREATE INDEX ix_scenarios_store_id ON scenarios (store_id)")
    op.execute("CREATE INDEX ix_batches_product_id ON batches (product_id)")
    op.execute("CREATE INDEX ix_links_store_id ON links (store_id)")
    op.execute("CREATE INDEX ix_movements_store_id ON movements (store_id)")
    op.execute("CREATE INDEX ix_movements_day ON movements (day)")
    op.execute("CREATE INDEX ix_movements_batch_id ON movements (batch_id)")
    if db.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Нарушена целостность базы")


def downgrade():
    raise RuntimeError("Переход к P2 только из отдельной резервной копии до миграции")
