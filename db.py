import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash


DEFAULT_MEMBERSHIP_PLANS = (
    ("Monthly", 1, 125.0),
    ("Yearly", 12, 1250.0),
)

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
        connection.executemany(
            """
            INSERT OR IGNORE INTO membership_plans (plan_name, duration_months, price)
            VALUES (?, ?, ?)
            """,
            DEFAULT_MEMBERSHIP_PLANS,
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
            CREATE UNIQUE INDEX IF NOT EXISTS purchases_user_day_unique
            ON purchases (user_id, purchase_date)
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
                workout_type TEXT NOT NULL DEFAULT 'regular'
                    CHECK (workout_type IN ('regular', 'special')),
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
        workout_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(workouts)")
        }
        if "workout_type" not in workout_columns:
            connection.execute(
                """
                ALTER TABLE workouts
                ADD COLUMN workout_type TEXT NOT NULL DEFAULT 'regular'
                """
            )
            connection.execute(
                """
                UPDATE workouts
                SET workout_type = (
                    SELECT ws.workout_type
                    FROM weekly_slots ws
                    WHERE ws.id = workouts.slot_id
                )
                WHERE EXISTS (
                    SELECT 1 FROM weekly_slots ws WHERE ws.id = workouts.slot_id
                )
                """
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS workouts_date_trainer_idx
            ON workouts (workout_date, trainer_id)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS workout_registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                workout_id INTEGER NOT NULL,
                registered_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'cancelled')),
                cancelled_at TEXT DEFAULT NULL,
                amount_paid REAL NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
                UNIQUE (user_id, workout_id),
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                FOREIGN KEY (workout_id) REFERENCES workouts (id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS workout_registrations_workout_status_idx
            ON workout_registrations (workout_id, status)
            """
        )
        # Cleanly retire legacy 'Annual' seed name if unused so only Monthly & Yearly exist
        annual_purchases = connection.execute(
            "SELECT COUNT(*) FROM purchases WHERE plan_name = 'Annual'"
        ).fetchone()[0]
        if annual_purchases == 0:
            connection.execute("DELETE FROM membership_plans WHERE plan_name = 'Annual'")
        connection.commit()


DEFAULT_SPECIAL_TRAININGS = (
    ("Dressage Precision", 95.0, 4, 8),
    ("Show Jumping Fundamentals", 110.0, 3, 10),
    ("Trail Endurance", 120.0, 5, 6),
    ("Cavaletti & Polework Rhythm", 80.0, 2, 12),
    ("Liberty & Groundwork Trust", 75.0, 1, 10),
    ("Core Seat Pilates", 70.0, 2, 16),
    ("Equine Balance & Mobility", 85.0, 3, 14),
)

DEFAULT_TRAINERS = (
    ("312458901", "Noa", "Ben-Ari", "1991-03-14", "052-4189021"),
    ("309841227", "Daniel", "Levy", "1988-09-22", "054-7731209"),
    ("315904332", "Tamar", "Shapira", "1993-06-05", "050-6294418"),
    ("306118745", "Amit", "Cohen", "1986-11-30", "053-8842105"),
    ("318274569", "Yael", "Mizrahi", "1994-01-19", "052-9053374"),
)

DEFAULT_TRAINER_CERTIFICATIONS = {
    "312458901": ("Dressage Precision", "Liberty & Groundwork Trust", "Equine Balance & Mobility"),
    "309841227": ("Show Jumping Fundamentals", "Trail Endurance", "Cavaletti & Polework Rhythm"),
    "315904332": ("Dressage Precision", "Core Seat Pilates", "Equine Balance & Mobility"),
    "306118745": ("Show Jumping Fundamentals", "Trail Endurance", "Liberty & Groundwork Trust"),
    "318274569": ("Cavaletti & Polework Rhythm", "Core Seat Pilates", "Dressage Precision"),
}


def seed_sample_workouts_data(database_path):
    """Idempotently populate ERD-aligned membership plans, trainers, special trainings,
    scheduled workouts, demo trainee states, and sample registrations when workouts are empty.
    """
    today = date.today()
    today_iso = today.isoformat()
    now_iso = datetime.now().replace(microsecond=0).isoformat(sep=" ")

    with closing(get_connection(database_path)) as connection:
        connection.executemany(
            """
            INSERT OR IGNORE INTO membership_plans (plan_name, duration_months, price)
            VALUES (?, ?, ?)
            """,
            DEFAULT_MEMBERSHIP_PLANS,
        )

        existing_workouts = connection.execute("SELECT COUNT(*) FROM workouts").fetchone()[0]
        if existing_workouts > 0:
            connection.commit()
            return

        admin_row = connection.execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        if admin_row is None:
            cursor = connection.execute(
                """
                INSERT INTO users (
                    id_number, email, password_hash, phone_number,
                    birthdate, first_name, last_name, registration_date,
                    city, street, house_number, health_declaration_signed,
                    approved, role
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "900000001",
                    "studio.admin@fittau.com",
                    generate_password_hash("Admin1234!"),
                    "050-0000001",
                    "1990-01-01",
                    "Studio",
                    "Administrator",
                    today_iso,
                    "Tel Aviv",
                    "Rothschild",
                    "1",
                    1,
                    1,
                    "admin",
                ),
            )
            admin_id = cursor.lastrowid
        else:
            admin_id = admin_row["id"]

        connection.executemany(
            """
            INSERT OR IGNORE INTO special_trainings (name, price, difficulty, max_participants)
            VALUES (?, ?, ?, ?)
            """,
            DEFAULT_SPECIAL_TRAININGS,
        )
        special_ids_by_name = {
            row["name"]: row["id"]
            for row in connection.execute("SELECT id, name FROM special_trainings").fetchall()
        }

        connection.executemany(
            """
            INSERT OR IGNORE INTO trainers (
                id_number, first_name, last_name, birthdate, phone_number
            ) VALUES (?, ?, ?, ?, ?)
            """,
            DEFAULT_TRAINERS,
        )
        trainer_ids_by_id_number = {
            row["id_number"]: row["id"]
            for row in connection.execute(
                "SELECT id, id_number FROM trainers WHERE removal_date IS NULL"
            ).fetchall()
        }

        for id_number, training_names in DEFAULT_TRAINER_CERTIFICATIONS.items():
            trainer_id = trainer_ids_by_id_number.get(id_number)
            if trainer_id is None:
                continue
            for training_name in training_names:
                special_id = special_ids_by_name.get(training_name)
                if special_id is not None:
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO trainer_certifications (
                            trainer_id, special_training_id
                        ) VALUES (?, ?)
                        """,
                        (trainer_id, special_id),
                    )

        active_trainer_ids = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM trainers WHERE removal_date IS NULL ORDER BY id ASC"
            ).fetchall()
        ]
        if not active_trainer_ids:
            connection.commit()
            return

        certified_by_special = {}
        for row in connection.execute(
            """
            SELECT tc.special_training_id, tc.trainer_id
            FROM trainer_certifications tc
            JOIN trainers t ON t.id = tc.trainer_id
            WHERE t.removal_date IS NULL
            ORDER BY tc.trainer_id ASC
            """
        ).fetchall():
            certified_by_special.setdefault(row["special_training_id"], []).append(
                row["trainer_id"]
            )

        slots_by_day = {}
        for row in connection.execute(
            """
            SELECT id, day_of_week, start_time, workout_type
            FROM weekly_slots
            ORDER BY day_of_week ASC, start_time ASC
            """
        ).fetchall():
            slots_by_day.setdefault(row["day_of_week"], []).append(row)

        ordered_special_ids = [
            special_ids_by_name[name]
            for name, *_ in DEFAULT_SPECIAL_TRAININGS
            if name in special_ids_by_name and certified_by_special.get(special_ids_by_name[name])
        ]

        regular_trainer_idx = 0
        special_cycle_idx = 0
        created_workout_ids = []

        # Schedule representative regular workouts over the next 14 days
        # and all special training types across the next 21 days (every specialty gets 1–2 dates).
        for day_offset in range(1, 22):
            target_date = today + timedelta(days=day_offset)
            target_iso = target_date.isoformat()
            sunday_dow = (target_date.weekday() + 1) % 7
            day_slots = slots_by_day.get(sunday_dow, [])

            regular_slots = [s for s in day_slots if s["workout_type"] == "regular"]
            special_slots = [s for s in day_slots if s["workout_type"] == "special"]

            if day_offset <= 14 and regular_slots:
                if len(regular_slots) >= 5:
                    # Sun / Tue / Thu: cover Morning (08:00), Mid-day (12:00), and Afternoon (16:00)
                    chosen_regular = [regular_slots[0], regular_slots[2], regular_slots[3]]
                else:
                    chosen_regular = regular_slots[:2]
                for slot in chosen_regular:
                    trainer_id = active_trainer_ids[regular_trainer_idx % len(active_trainer_ids)]
                    regular_trainer_idx += 1
                    cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO workouts (
                            workout_date, slot_id, workout_type,
                            special_training_id, trainer_id, admin_user_id
                        ) VALUES (?, ?, 'regular', NULL, ?, ?)
                        """,
                        (target_iso, slot["id"], trainer_id, admin_id),
                    )
                    if cursor.lastrowid:
                        created_workout_ids.append(cursor.lastrowid)

            if ordered_special_ids and special_slots:
                for slot in special_slots:
                    special_id = ordered_special_ids[special_cycle_idx % len(ordered_special_ids)]
                    eligible = certified_by_special[special_id]
                    trainer_id = eligible[(special_cycle_idx // len(ordered_special_ids)) % len(eligible)]
                    special_cycle_idx += 1
                    cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO workouts (
                            workout_date, slot_id, workout_type,
                            special_training_id, trainer_id, admin_user_id
                        ) VALUES (?, ?, 'special', ?, ?, ?)
                        """,
                        (target_iso, slot["id"], special_id, trainer_id, admin_id),
                    )
                    if cursor.lastrowid:
                        created_workout_ids.append(cursor.lastrowid)

        # Seed demo trainee accounts for inspecting State 2 (no membership) and State 3 (active membership)
        demo_users = (
            (
                "319000101",
                "trainee@fittau.com",
                generate_password_hash("Trainee1234!"),
                "050-3190101",
                "1999-05-10",
                "Maya",
                "Cohen",
                today_iso,
                "Tel Aviv",
                "Dizengoff",
                "42",
                1,
                1,
                "trainee",
            ),
            (
                "319000102",
                "member@fittau.com",
                generate_password_hash("Member1234!"),
                "050-3190102",
                "1997-08-20",
                "Ori",
                "Levi",
                today_iso,
                "Haifa",
                "Carmel",
                "18",
                1,
                1,
                "trainee",
            ),
        )
        for demo_user in demo_users:
            connection.execute(
                """
                INSERT OR IGNORE INTO users (
                    id_number, email, password_hash, phone_number,
                    birthdate, first_name, last_name, registration_date,
                    city, street, house_number, health_declaration_signed,
                    approved, role
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                demo_user,
            )

        member_row = connection.execute(
            "SELECT id FROM users WHERE email = 'member@fittau.com'"
        ).fetchone()
        if member_row is not None:
            member_id = member_row["id"]
            connection.execute(
                """
                INSERT OR IGNORE INTO purchases (
                    user_id, plan_name, start_date, end_date, purchase_date, amount_paid
                ) VALUES (?, 'Monthly', ?, ?, ?, 125.0)
                """,
                (
                    member_id,
                    (today - timedelta(days=1)).isoformat(),
                    (today + timedelta(days=29)).isoformat(),
                    today_iso,
                ),
            )
            for workout_id in created_workout_ids[:4]:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO workout_registrations (
                        user_id, workout_id, registered_at, status, cancelled_at, amount_paid
                    ) VALUES (?, ?, ?, 'active', NULL, 0.0)
                    """,
                    (member_id, workout_id, now_iso),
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