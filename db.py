import sqlite3
from contextlib import closing
from pathlib import Path


def get_connection(database_path):
    database = Path(database_path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(database_path):
    with closing(get_connection(database_path)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_number TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                birthdate TEXT NOT NULL DEFAULT '',
                first_name TEXT NOT NULL DEFAULT '',
                last_name TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                street TEXT NOT NULL DEFAULT '',
                house_number TEXT NOT NULL DEFAULT '',
                health_declaration_signed INTEGER NOT NULL DEFAULT 0
                    CHECK (health_declaration_signed IN (0, 1)),
                approved INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1))
            )
            """
        )
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)")
        }
        additions = {
            "id_number": "TEXT NOT NULL DEFAULT ''",
            "birthdate": "TEXT NOT NULL DEFAULT ''",
            "first_name": "TEXT NOT NULL DEFAULT ''",
            "last_name": "TEXT NOT NULL DEFAULT ''",
            "city": "TEXT NOT NULL DEFAULT ''",
            "street": "TEXT NOT NULL DEFAULT ''",
            "house_number": "TEXT NOT NULL DEFAULT ''",
            "health_declaration_signed": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, definition in additions.items():
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE users ADD COLUMN {column} {definition}"
                )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS users_id_number_unique
            ON users (id_number)
            WHERE id_number != ''
            """
        )
        connection.commit()