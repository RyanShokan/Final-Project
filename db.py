import re
import sqlite3
from contextlib import closing
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
SCHEMA_SQL_PATH = BASE_DIR / "FITTAU.sql"
DATA_SQL_PATH = BASE_DIR / "The data.sql"

COLUMN_ALIASES = {
    "Trainee": {
        "approved_by_manager": "is_approved_by_manager",
        "health_declaration_signed": "has_signed_health_declaration",
    },
    "Purchase": {
        "purchase_timestamp": "purchase_date",
        "amount_paid": "actual_amount_paid",
    },
    "Registration": {
        "registration_timestamp": "registration_datetime",
        "status": "registration_status",
        "amount_paid": "actual_amount_paid",
        "cancellation_timestamp": "cancellation_datetime",
    },
}

REGISTRATION_STATUS_MAP = {
    "registered": "active",
    "active": "active",
    "cancelled": "cancelled",
    "canceled": "cancelled",
}


def resolve_data_sql_path(data_path=None):
    if data_path is not None:
        return Path(data_path)
    if DATA_SQL_PATH.exists():
        return DATA_SQL_PATH
    alt_path = BASE_DIR / "The Data.sql"
    if alt_path.exists():
        return alt_path
    return DATA_SQL_PATH


def get_connection(database_path):
    database = Path(database_path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def translate_schema_to_sqlite(raw_sql):
    """Translate MySQL DDL from FITTAU.sql into SQLite-compatible DDL while
    preserving all 10 tables, columns, primary keys, foreign keys, and checks.
    """
    sql = re.sub(
        r"(?im)^\s*CREATE\s+SCHEMA\b.*?;\s*$",
        "",
        raw_sql,
    )
    sql = re.sub(
        r"(?im)^\s*USE\s+\w+\s*;\s*$",
        "",
        sql,
    )
    sql = re.sub(
        r"(?i)\bSET\s+FOREIGN_KEY_CHECKS\s*=\s*0\s*;",
        "PRAGMA foreign_keys = OFF;",
        sql,
    )
    sql = re.sub(
        r"(?i)\bSET\s+FOREIGN_KEY_CHECKS\s*=\s*1\s*;",
        "PRAGMA foreign_keys = ON;",
        sql,
    )
    sql = re.sub(
        r"(?i)\bCREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS\b)",
        "CREATE TABLE IF NOT EXISTS ",
        sql,
    )
    # Match MySQL's default case-insensitive VARCHAR collation for email and workout_type
    sql = re.sub(
        r"(?i)(\bemail\s+VARCHAR\(\d+\)\s+NOT\s+NULL)\b",
        r"\1 COLLATE NOCASE",
        sql,
    )
    sql = re.sub(
        r"(?i)(\bworkout_type\s+VARCHAR\(\d+\)\s+NOT\s+NULL)\b",
        r"\1 COLLATE NOCASE",
        sql,
    )
    # Allow updating Special_Workout.workout_name to cascade cleanly to child tables
    sql = re.sub(
        r"(?i)(REFERENCES\s+Special_Workout\s*\(\s*workout_name\s*\))(?!\s+ON\s+UPDATE)",
        r"\1 ON UPDATE CASCADE",
        sql,
    )
    return sql


def _parse_sql_literal(token):
    token = token.strip()
    if token.upper() == "NULL":
        return None
    if token.upper() == "TRUE":
        return 1
    if token.upper() == "FALSE":
        return 0
    if len(token) >= 2 and token[0] == "'" and token[-1] == "'":
        return token[1:-1].replace("''", "'")
    try:
        if "." in token:
            return float(token)
        return int(token)
    except ValueError:
        return token


def _parse_values_tuples(values_clause):
    """Parse SQL VALUES tuples like ('a', 1, NULL), ('b', 2, 'x') into Python tuples."""
    rows = []
    current_row = None
    buf = []
    in_string = False
    i = 0
    length = len(values_clause)

    while i < length:
        ch = values_clause[i]
        if in_string:
            buf.append(ch)
            if ch == "'":
                if i + 1 < length and values_clause[i + 1] == "'":
                    buf.append("'")
                    i += 1
                else:
                    in_string = False
        else:
            if ch == "'":
                in_string = True
                buf.append(ch)
            elif ch == "(" and current_row is None:
                current_row = []
                buf = []
            elif ch == "," and current_row is not None:
                current_row.append(_parse_sql_literal("".join(buf)))
                buf = []
            elif ch == ")" and current_row is not None:
                current_row.append(_parse_sql_literal("".join(buf)))
                rows.append(tuple(current_row))
                current_row = None
                buf = []
            elif current_row is not None:
                buf.append(ch)
        i += 1

    return rows


def _split_sql_statements(raw_sql):
    """Split a SQL script into individual statements while respecting single-quoted strings and -- comments."""
    statements = []
    buf = []
    in_string = False
    i = 0
    length = len(raw_sql)

    while i < length:
        ch = raw_sql[i]
        if in_string:
            buf.append(ch)
            if ch == "'":
                if i + 1 < length and raw_sql[i + 1] == "'":
                    buf.append("'")
                    i += 1
                else:
                    in_string = False
        else:
            if ch == "-" and i + 1 < length and raw_sql[i + 1] == "-":
                newline = raw_sql.find("\n", i)
                if newline == -1:
                    break
                i = newline
                buf.append("\n")
            elif ch == "'":
                in_string = True
                buf.append(ch)
            elif ch == ";":
                stmt = "".join(buf).strip()
                if stmt:
                    statements.append(stmt)
                buf = []
            else:
                buf.append(ch)
        i += 1

    trailing = "".join(buf).strip()
    if trailing:
        statements.append(trailing)
    return statements


def parse_data_sql_inserts(raw_sql):
    """Parse INSERT INTO statements from The data.sql and normalize them to FITTAU.sql's schema."""
    insert_pattern = re.compile(
        r"(?is)^INSERT\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]+)\)\s*VALUES\s*(.+)$"
    )
    parsed = []

    for stmt in _split_sql_statements(raw_sql):
        match = insert_pattern.match(stmt)
        if not match:
            continue
        table_name = match.group(1)
        raw_columns = [col.strip().strip("`\"") for col in match.group(2).split(",")]
        aliases = COLUMN_ALIASES.get(table_name, {})
        columns = [aliases.get(col, col) for col in raw_columns]
        raw_rows = _parse_values_tuples(match.group(3))

        adapted_rows = []
        for row in raw_rows:
            values = list(row)
            if table_name == "Fixed_Slot" and "workout_type" in columns:
                idx = columns.index("workout_type")
                if isinstance(values[idx], str):
                    values[idx] = values[idx].strip().lower()
            elif table_name == "Purchase" and "purchase_date" in columns:
                idx = columns.index("purchase_date")
                if isinstance(values[idx], str) and len(values[idx]) >= 10:
                    values[idx] = values[idx][:10]
            elif table_name == "Registration" and "registration_status" in columns:
                idx = columns.index("registration_status")
                if isinstance(values[idx], str):
                    mapped = REGISTRATION_STATUS_MAP.get(values[idx].strip().lower())
                    if mapped is not None:
                        values[idx] = mapped
            adapted_rows.append(tuple(values))

        parsed.append((table_name, columns, adapted_rows))

    return parsed


def initialize_database(database_path, schema_path=SCHEMA_SQL_PATH):
    """Create the FITTAU database schema directly from FITTAU.sql."""
    schema_file = Path(schema_path)
    raw_sql = schema_file.read_text(encoding="utf-8")
    sqlite_ddl = translate_schema_to_sqlite(raw_sql)

    with closing(get_connection(database_path)) as connection:
        connection.executescript(sqlite_ddl)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.commit()


def seed_database_from_sql(database_path, data_path=None):
    """Idempotently populate the FITTAU database using INSERT statements from The data.sql."""
    data_file = resolve_data_sql_path(data_path)
    if not data_file.exists():
        raise FileNotFoundError(f"Seed data SQL file not found: {data_file}")

    with closing(get_connection(database_path)) as connection:
        already_seeded = (
            connection.execute("SELECT COUNT(*) FROM Manager").fetchone()[0] > 0
            or connection.execute("SELECT COUNT(*) FROM Trainee").fetchone()[0] > 0
            or connection.execute("SELECT COUNT(*) FROM Fixed_Slot").fetchone()[0] > 0
        )
        if already_seeded:
            return

        raw_sql = data_file.read_text(encoding="utf-8")
        inserts = parse_data_sql_inserts(raw_sql)

        connection.execute("PRAGMA foreign_keys = ON")
        for table_name, columns, rows in inserts:
            if not rows:
                continue
            cols_sql = ", ".join(columns)
            placeholders = ", ".join("?" for _ in columns)
            connection.executemany(
                f"INSERT INTO {table_name} ({cols_sql}) VALUES ({placeholders})",
                rows,
            )
        connection.commit()


def reset_database(database_path, schema_path=SCHEMA_SQL_PATH, data_path=None):
    """Delete an existing database file and rebuild it cleanly from FITTAU.sql and The data.sql."""
    database = Path(database_path)
    if database.exists():
        database.unlink()
    initialize_database(database, schema_path=schema_path)
    seed_database_from_sql(database, data_path=data_path)
