import json
import os
import re
import sqlite3
import ssl
from contextlib import closing
from functools import cache
from pathlib import Path

import pymysql
from pymysql.constants import FIELD_TYPE
from pymysql.converters import conversions


BASE_DIR = Path(__file__).resolve().parent
SCHEMA_SQL_PATH = BASE_DIR / "FITTAU.sql"
DATA_SQL_PATH = BASE_DIR / "The data.sql"
MYSQL_SETTINGS_FILE = "mysql.json"
MYSQL_CHECK_VIOLATED = 3819  # MySQL error number for a broken CHECK constraint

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


def resolve_database(instance_path):
    """Choose the database: an SQLite file path, or a dict of MySQL settings.

    The live site sets FITTAU_MYSQL_HOST and the other MySQL settings in Azure. Without them,
    FITTAU_DATABASE means SQLite, and otherwise MySQL is used when instance/mysql.json exists.
    """
    if os.environ.get("FITTAU_MYSQL_HOST"):
        return {
            "host": os.environ["FITTAU_MYSQL_HOST"],
            "user": os.environ["FITTAU_MYSQL_USER"],
            "password": os.environ["FITTAU_MYSQL_PASSWORD"],
            "database": os.environ.get("FITTAU_MYSQL_DATABASE", "FITTAU"),
            "verify_certificate": True,
        }
    if os.environ.get("FITTAU_DATABASE"):
        return os.environ["FITTAU_DATABASE"]
    settings_path = Path(instance_path) / MYSQL_SETTINGS_FILE
    if settings_path.exists():
        return json.loads(settings_path.read_text(encoding="utf-8"))
    return str(Path(instance_path) / "fittau.sqlite")


def is_mysql(database):
    return isinstance(database, dict)


# Dates and times stay as text, exactly as SQLite returns them.
MYSQL_CONVERSIONS = {
    key: value
    for key, value in conversions.items()
    if key not in (FIELD_TYPE.DATE, FIELD_TYPE.TIME, FIELD_TYPE.DATETIME, FIELD_TYPE.TIMESTAMP)
}


def _parse_decimal(text):
    number = float(text)
    return int(number) if number.is_integer() else number


MYSQL_CONVERSIONS[FIELD_TYPE.DECIMAL] = _parse_decimal
MYSQL_CONVERSIONS[FIELD_TYPE.NEWDECIMAL] = _parse_decimal


@cache
def _tls_context(verify_certificate):
    """Encryption settings for MySQL, built once because building them makes each page slower."""
    if verify_certificate:
        # Only the hosted server needs this package.
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    # A local MySQL server signs its own certificate, so there is nothing to check it against.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class MySQLConnection:
    """A MySQL connection used the same way as an SQLite one: ? and :name parameters,
    rows read by column name, and sqlite3.IntegrityError when a constraint is broken.
    """

    def __init__(self, settings):
        self._connection = pymysql.connect(
            host=settings.get("host", "127.0.0.1"),
            port=int(settings.get("port", 3306)),
            user=settings["user"],
            password=settings["password"],
            database=settings.get("database", "FITTAU"),
            charset="utf8mb4",
            ssl=_tls_context(settings.get("verify_certificate", False)),
            cursorclass=pymysql.cursors.DictCursor,
            conv=MYSQL_CONVERSIONS,
            # Count matched rows, like SQLite, and let || join text.
            client_flag=pymysql.constants.CLIENT.FOUND_ROWS,
            init_command="SET SESSION sql_mode = CONCAT(@@sql_mode, ',PIPES_AS_CONCAT')",
        )

    @staticmethod
    def _translate(sql):
        def replace(match):
            if match.group(1):
                return f"%({match.group(1)})s"
            return "%s" if match.group(0) == "?" else match.group(0)

        return re.sub(r"'[^']*'|\?|:([A-Za-z_]\w*)", replace, sql.replace("%", "%%"))

    def _run(self, method_name, sql, parameters):
        cursor = self._connection.cursor()
        try:
            getattr(cursor, method_name)(self._translate(sql), parameters)
        except pymysql.err.IntegrityError as error:
            raise sqlite3.IntegrityError(*error.args) from error
        except pymysql.err.OperationalError as error:
            if error.args[0] == MYSQL_CHECK_VIOLATED:
                raise sqlite3.IntegrityError(*error.args) from error
            raise
        return cursor

    def execute(self, sql, parameters=()):
        return self._run("execute", sql, parameters)

    def executemany(self, sql, rows):
        return self._run("executemany", sql, rows)

    def commit(self):
        self._connection.commit()

    def close(self):
        """Close the connection; changes that were not committed are undone."""
        self._connection.close()


def get_connection(database):
    if is_mysql(database):
        return MySQLConnection(database)
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def lock_for_booking(connection, trainee_id, workout_date, start_time):
    """Hold other bookings of this trainee or this workout until the transaction ends."""
    if isinstance(connection, MySQLConnection):
        connection.execute(
            "SELECT trainee_id FROM Trainee WHERE trainee_id = ? FOR UPDATE", (trainee_id,)
        )
        connection.execute(
            "SELECT workout_date FROM Workout WHERE workout_date = ? AND start_time = ? FOR UPDATE",
            (workout_date, start_time),
        )
    else:
        connection.execute("BEGIN IMMEDIATE")


def prepare_schema(raw_sql):
    """Adjust FITTAU.sql, for both databases, so it can run again on a database that has the tables."""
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
        r"(?i)\bCREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS\b)",
        "CREATE TABLE IF NOT EXISTS ",
        sql,
    )
    # Allow updating Special_Workout.workout_name to cascade cleanly to child tables
    sql = re.sub(
        r"(?i)(REFERENCES\s+Special_Workout\s*\(\s*workout_name\s*\))(?!\s+ON\s+UPDATE)",
        r"\1 ON UPDATE CASCADE",
        sql,
    )
    return sql


def translate_schema_to_sqlite(raw_sql):
    """Translate MySQL DDL from FITTAU.sql into SQLite-compatible DDL while
    preserving all 10 tables, columns, primary keys, foreign keys, and checks.
    """
    sql = re.sub(
        r"(?i)\bSET\s+FOREIGN_KEY_CHECKS\s*=\s*0\s*;",
        "PRAGMA foreign_keys = OFF;",
        prepare_schema(raw_sql),
    )
    sql = re.sub(
        r"(?i)\bSET\s+FOREIGN_KEY_CHECKS\s*=\s*1\s*;",
        "PRAGMA foreign_keys = ON;",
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


def create_mysql_database(settings):
    """Create the MySQL database if the server does not have it yet."""
    name = settings.get("database", "FITTAU")
    if not re.fullmatch(r"\w+", name):
        raise ValueError(f"Invalid MySQL database name: {name}")
    # information_schema always exists, so it is a safe place to connect to first.
    with closing(get_connection({**settings, "database": "information_schema"})) as connection:
        connection.execute(f"CREATE DATABASE IF NOT EXISTS {name} CHARACTER SET utf8mb4")


def initialize_database(database, schema_path=SCHEMA_SQL_PATH):
    """Create the FITTAU database schema directly from FITTAU.sql."""
    schema_file = Path(schema_path)
    raw_sql = schema_file.read_text(encoding="utf-8")
    if is_mysql(database):
        create_mysql_database(database)
        with closing(get_connection(database)) as connection:
            for statement in _split_sql_statements(prepare_schema(raw_sql)):
                connection.execute(statement)
        return

    sqlite_ddl = translate_schema_to_sqlite(raw_sql)

    with closing(get_connection(database)) as connection:
        connection.executescript(sqlite_ddl)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.commit()


def seed_database_from_sql(database, data_path=None):
    """Idempotently populate the FITTAU database using INSERT statements from The data.sql."""
    data_file = resolve_data_sql_path(data_path)
    if not data_file.exists():
        raise FileNotFoundError(f"Seed data SQL file not found: {data_file}")

    with closing(get_connection(database)) as connection:
        already_seeded = (
            connection.execute("SELECT 1 AS found FROM Manager LIMIT 1").fetchone()
            or connection.execute("SELECT 1 AS found FROM Trainee LIMIT 1").fetchone()
            or connection.execute("SELECT 1 AS found FROM Fixed_Slot LIMIT 1").fetchone()
        )
        if already_seeded:
            return

        raw_sql = data_file.read_text(encoding="utf-8")
        inserts = parse_data_sql_inserts(raw_sql)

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
    """Delete an existing SQLite database file and rebuild it cleanly from FITTAU.sql and The data.sql."""
    database = Path(database_path)
    if database.exists():
        database.unlink()
    initialize_database(database, schema_path=schema_path)
    seed_database_from_sql(database, data_path=data_path)
