import sqlite3
from contextlib import closing
from pathlib import Path


DEFAULT_WEEKLY_SLOTS = (
    # Sunday (0): 5 regular
    (0, "Sunday", "08:00", "09:00", "regular"),
    (0, "Sunday", "10:00", "11:00", "regular"),
    (0, "Sunday", "12:00", "13:00", "regular"),
    (0, "Sunday", "16:00", "17:00", "regular"),
    (0, "Sunday", "18:00", "19:00", "regular"),
    # Monday (1): 2 regular, 2 special
    (1, "Monday", "08:00", "09:00", "regular"),
    (1, "Monday", "10:00", "11:00", "special"),
    (1, "Monday", "16:00", "17:00", "regular"),
    (1, "Monday", "18:00", "19:00", "special"),
    # Tuesday (2): 5 regular
    (2, "Tuesday", "08:00", "09:00", "regular"),
    (2, "Tuesday", "10:00", "11:00", "regular"),
    (2, "Tuesday", "12:00", "13:00", "regular"),
    (2, "Tuesday", "16:00", "17:00", "regular"),
    (2, "Tuesday", "18:00", "19:00", "regular"),
    # Wednesday (3): 2 regular, 2 special
    (3, "Wednesday", "08:00", "09:00", "regular"),
    (3, "Wednesday", "10:00", "11:00", "special"),
    (3, "Wednesday", "16:00", "17:00", "regular"),
    (3, "Wednesday", "18:00", "19:00", "special"),
    # Thursday (4): 5 regular
    (4, "Thursday", "08:00", "09:00", "regular"),
    (4, "Thursday", "10:00", "11:00", "regular"),
    (4, "Thursday", "12:00", "13:00", "regular"),
    (4, "Thursday", "16:00", "17:00", "regular"),
    (4, "Thursday", "18:00", "19:00", "regular"),
    # Friday (5): 2 regular
    (5, "Friday", "08:00", "09:00", "regular"),
    (5, "Friday", "10:00", "11:00", "regular"),
    # Saturday (6): 1 regular
    (6, "Saturday", "09:00", "10:00", "regular"),
)


def get_connection(database_path):
    database = Path(database_path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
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
                phone_number TEXT NOT NULL DEFAULT '',
                birthdate TEXT NOT NULL DEFAULT '',
                first_name TEXT NOT NULL DEFAULT '',
                last_name TEXT NOT NULL DEFAULT '',
                registration_date TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                street TEXT NOT NULL DEFAULT '',
                house_number TEXT NOT NULL DEFAULT '',
                health_declaration_signed INTEGER NOT NULL DEFAULT 0
                    CHECK (health_declaration_signed IN (0, 1)),
                approved INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1)),
                role TEXT NOT NULL DEFAULT 'trainee'
                    CHECK (role IN ('trainee', 'admin'))
            )
            """
        )
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)")
        }
        additions = {
            "id_number": "TEXT NOT NULL DEFAULT ''",
            "phone_number": "TEXT NOT NULL DEFAULT ''",
            "birthdate": "TEXT NOT NULL DEFAULT ''",
            "first_name": "TEXT NOT NULL DEFAULT ''",
            "last_name": "TEXT NOT NULL DEFAULT ''",
            "registration_date": "TEXT NOT NULL DEFAULT ''",
            "city": "TEXT NOT NULL DEFAULT ''",
            "street": "TEXT NOT NULL DEFAULT ''",
            "house_number": "TEXT NOT NULL DEFAULT ''",
            "health_declaration_signed": "INTEGER NOT NULL DEFAULT 0",
            "role": "TEXT NOT NULL DEFAULT 'trainee'",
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS membership_plans (
                plan_name TEXT PRIMARY KEY,
                duration_months INTEGER NOT NULL CHECK (duration_months > 0),
                price REAL NOT NULL CHECK (price >= 0)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                plan_name TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                purchase_date TEXT NOT NULL,
                amount_paid REAL NOT NULL CHECK (amount_paid >= 0),
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                FOREIGN KEY (plan_name) REFERENCES membership_plans (plan_name)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS purchases_user_dates_idx
            ON purchases (user_id, start_date, end_date)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS special_trainings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                price REAL NOT NULL CHECK (price >= 0),
                difficulty INTEGER NOT NULL CHECK (difficulty BETWEEN 1 AND 5),
                max_participants INTEGER NOT NULL CHECK (max_participants BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS trainers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_number TEXT NOT NULL UNIQUE,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                birthdate TEXT NOT NULL,
                phone_number TEXT NOT NULL,
                removal_date TEXT DEFAULT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS trainer_certifications (
                trainer_id INTEGER NOT NULL,
                special_training_id INTEGER NOT NULL,
                PRIMARY KEY (trainer_id, special_training_id),
                FOREIGN KEY (trainer_id) REFERENCES trainers (id) ON DELETE CASCADE,
                FOREIGN KEY (special_training_id) REFERENCES special_trainings (id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS weekly_slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
                day_name TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                workout_type TEXT NOT NULL CHECK (workout_type IN ('regular', 'special')),
                UNIQUE (day_of_week, start_time)
            )
            """
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO weekly_slots (
                day_of_week, day_name, start_time, end_time, workout_type
            ) VALUES (?, ?, ?, ?, ?)
            """,
            DEFAULT_WEEKLY_SLOTS,
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workout_date TEXT NOT NULL,
                slot_id INTEGER NOT NULL,
                special_training_id INTEGER DEFAULT NULL,
                trainer_id INTEGER NOT NULL,
                admin_user_id INTEGER NOT NULL,
                UNIQUE (workout_date, slot_id),
                FOREIGN KEY (slot_id) REFERENCES weekly_slots (id),
                FOREIGN KEY (special_training_id) REFERENCES special_trainings (id),
                FOREIGN KEY (trainer_id) REFERENCES trainers (id),
                FOREIGN KEY (admin_user_id) REFERENCES users (id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS workouts_date_trainer_idx
            ON workouts (workout_date, trainer_id)
            """
        )
        connection.commit()


def ensure_admin_users(database_path, admin_emails):
    normalized_emails = [
        email.strip().casefold()
        for email in admin_emails
        if email and email.strip()
    ]
    if not normalized_emails:
        return
    with closing(get_connection(database_path)) as connection:
        for email in normalized_emails:
            connection.execute(
                """
                UPDATE users
                SET role = 'admin', approved = 1
                WHERE email = ?
                """,
                (email,),
            )
        connection.commit()