import calendar
import json
import math
import mimetypes
import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, time as dt_time, timedelta
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    get_connection,
    initialize_database,
    lock_for_booking,
    resolve_database,
    seed_database_from_sql,
)
from report_exports import (
    best_trainer_sheets,
    build_workbook,
    income_sheets,
    new_members_sheets,
    special_workouts_sheets,
)
from reports import (
    BUYER_ORDERS,
    INCOME_TYPES,
    get_best_trainer_report,
    get_income_months,
    get_income_report,
    get_new_member_years,
    get_new_members_report,
    get_special_workout_years,
    get_special_workouts_report,
    get_taught_months,
)

from user_icons import HORSES, get_icon, resolve_icons_file, save_icon


DEFAULT_ADMIN_EMAILS = ("ryanshowgan2003@gmail.com",)
WORKOUT_DURATION_MINUTES = 60
REGISTRATION_WINDOW_DAYS = 14
REGULAR_MAX_PARTICIPANTS = 20
WEEKLY_REGULAR_LIMIT = 3
MONTHLY_FREE_SPECIAL_LIMIT = 2
MAX_PRICE = 99_999_999.99  # The most a DECIMAL(10,2) column can hold.

DAY_NAME_TO_SUNDAY_INDEX = {
    "Sunday": 0,
    "Monday": 1,
    "Tuesday": 2,
    "Wednesday": 3,
    "Thursday": 4,
    "Friday": 5,
    "Saturday": 6,
}


def load_admin_emails():
    raw_value = os.environ.get("FITTAU_ADMIN_EMAILS")
    if raw_value is None:
        return {email.casefold() for email in DEFAULT_ADMIN_EMAILS}
    return {
        email.strip().casefold()
        for email in raw_value.split(",")
        if email.strip()
    }


def verify_password(stored_password, candidate_password):
    if not stored_password or candidate_password is None:
        return False
    if stored_password.startswith(("scrypt:", "pbkdf2:")):
        return check_password_hash(stored_password, candidate_password)
    return secrets.compare_digest(stored_password, candidate_password)


def slugify_identifier(text):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).casefold()).strip("-")
    return slug or "item"


def to_iso_date(raw_value):
    if raw_value is None or raw_value == "":
        return ""
    if isinstance(raw_value, datetime):
        return raw_value.date().isoformat()
    if isinstance(raw_value, date):
        return raw_value.isoformat()
    return str(raw_value)[:10]


def format_time_hhmmss(raw_time):
    if raw_time is None or raw_time == "":
        return ""
    if isinstance(raw_time, timedelta):
        total_seconds = int(raw_time.total_seconds()) % (24 * 3600)
        hours, rem = divmod(total_seconds, 3600)
        minutes, seconds = divmod(rem, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    if isinstance(raw_time, dt_time):
        return raw_time.strftime("%H:%M:%S")
    parts = str(raw_time).split(":")
    try:
        if len(parts) == 2:
            return f"{int(parts[0]):02d}:{int(parts[1]):02d}:00"
        if len(parts) >= 3:
            return f"{int(parts[0]):02d}:{int(parts[1]):02d}:{int(parts[2]):02d}"
    except ValueError:
        pass
    return str(raw_time)


def format_time_hhmm(raw_time):
    hhmmss = format_time_hhmmss(raw_time)
    return hhmmss[:5] if len(hhmmss) >= 5 else hhmmss


def compute_end_time_hhmm(raw_start_time, duration_minutes=WORKOUT_DURATION_MINUTES):
    start_minutes = time_to_minutes(raw_start_time)
    if start_minutes < 0:
        return ""
    end_minutes = (start_minutes + duration_minutes) % (24 * 60)
    hours, mins = divmod(end_minutes, 60)
    return f"{hours:02d}:{mins:02d}"


app = Flask(__name__)
mimetypes.add_type("image/webp", ".webp")
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = resolve_database(app.instance_path)
app.config["USER_ICONS_FILE"] = resolve_icons_file(app.instance_path)
app.config["ADMIN_EMAILS"] = load_admin_emails()
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = timedelta(days=7)
initialize_database(app.config["DATABASE"])
if os.environ.get("FITTAU_SKIP_SEED") != "1":
    seed_database_from_sql(app.config["DATABASE"])


def get_current_user():
    if "current_user" not in g:
        user_id = session.get("user_id")
        user_role = session.get("user_role")
        if not user_id or user_role not in ("admin", "trainee"):
            g.current_user = None
        else:
            with closing(get_connection(app.config["DATABASE"])) as connection:
                if user_role == "admin":
                    row = connection.execute(
                        """
                        SELECT
                            manager_id, email, password, birth_date,
                            first_name, last_name, phone_number
                        FROM Manager
                        WHERE manager_id = ?
                        """,
                        (str(user_id),),
                    ).fetchone()
                    if row is None:
                        user = None
                    else:
                        user = {
                            "id": row["manager_id"],
                            "id_number": row["manager_id"],
                            "email": row["email"],
                            "password": row["password"],
                            "birth_date": to_iso_date(row["birth_date"]),
                            "first_name": row["first_name"],
                            "last_name": row["last_name"],
                            "phone_number": row["phone_number"],
                            "registration_date": "",
                            "city": "",
                            "street": "",
                            "house_number": "",
                            "health_declaration_signed": 1,
                            "approved": 1,
                            "role": "admin",
                        }
                else:
                    row = connection.execute(
                        """
                        SELECT
                            trainee_id, email, password, birth_date,
                            first_name, last_name, phone_number, registration_date,
                            city, street, house_number,
                            is_approved_by_manager, has_signed_health_declaration
                        FROM Trainee
                        WHERE trainee_id = ?
                        """,
                        (str(user_id),),
                    ).fetchone()
                    if row is None:
                        user = None
                    else:
                        user = {
                            "id": row["trainee_id"],
                            "id_number": row["trainee_id"],
                            "email": row["email"],
                            "password": row["password"],
                            "birth_date": to_iso_date(row["birth_date"]),
                            "first_name": row["first_name"],
                            "last_name": row["last_name"],
                            "phone_number": row["phone_number"],
                            "registration_date": to_iso_date(row["registration_date"]),
                            "city": row["city"],
                            "street": row["street"],
                            "house_number": row["house_number"],
                            "health_declaration_signed": int(row["has_signed_health_declaration"]),
                            "approved": int(row["is_approved_by_manager"]),
                            "role": "trainee",
                        }
            if user is None:
                session.clear()
            g.current_user = user
    return g.current_user


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if get_current_user() is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if user is None:
            return redirect(url_for("login"))
        if user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped_view


def format_display_date(raw_value):
    if not raw_value:
        return ""
    if isinstance(raw_value, datetime):
        return raw_value.date().strftime("%b %d, %Y")
    if isinstance(raw_value, date):
        return raw_value.strftime("%b %d, %Y")
    try:
        return date.fromisoformat(str(raw_value)[:10]).strftime("%b %d, %Y")
    except ValueError:
        return str(raw_value)


def format_shekel_price(amount):
    rounded = round(float(amount), 2)
    if rounded.is_integer():
        return f"₪{int(rounded):,}"
    return f"₪{rounded:,.2f}"


def add_months(start_date, months):
    total_months = (start_date.year * 12 + (start_date.month - 1)) + months
    target_year, target_month_zero = divmod(total_months, 12)
    target_month = target_month_zero + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    return date(target_year, target_month, min(start_date.day, last_day))


def get_membership_plans_data(connection):
    rows = connection.execute(
        """
        SELECT plan_name, duration_months, price
        FROM Subscription_Plan
        ORDER BY duration_months ASC, LOWER(plan_name) ASC
        """
    ).fetchall()

    monthly_price = None
    for row in rows:
        if row["duration_months"] == 1:
            monthly_price = float(row["price"])
            break

    plans = []
    for row in rows:
        price = round(float(row["price"]), 2)
        duration = int(row["duration_months"])
        is_yearly = duration == 12
        has_discount = False
        regular_price_display = None
        savings_display = None
        discount_footnote = None
        monthly_equivalent_display = None

        if is_yearly and monthly_price is not None and monthly_price > 0:
            regular_yearly = round(monthly_price * 12, 2)
            savings = round(regular_yearly - price, 2)
            if savings > 0:
                has_discount = True
                regular_price_display = format_shekel_price(regular_yearly)
                savings_display = f"Save {format_shekel_price(savings)}"
                if abs(price - monthly_price * 10) < 0.01:
                    discount_footnote = "* For the price of 10 months"
                else:
                    equiv = price / monthly_price
                    equiv_str = (
                        f"{int(round(equiv))}"
                        if abs(equiv - round(equiv)) < 0.05
                        else f"{equiv:.1f}"
                    )
                    discount_footnote = (
                        f"* For the price of {equiv_str} months "
                        f"(save {format_shekel_price(savings)} vs. 12 monthly payments)"
                    )

        if duration > 1:
            monthly_equivalent_display = f"{format_shekel_price(price / duration)} / month effective"

        if duration == 1:
            period_label = "/ month"
            duration_label = "1 month"
            tagline = "Flexible month-to-month access"
        elif duration == 12:
            period_label = "/ year"
            duration_label = "12 months"
            tagline = "Full-year commitment with member savings"
        else:
            period_label = f"/ {duration} months"
            duration_label = f"{duration} months"
            tagline = "Studio membership plan"

        plans.append({
            "plan_name": row["plan_name"],
            "duration_months": duration,
            "duration_label": duration_label,
            "period_label": period_label,
            "tagline": tagline,
            "price": price,
            "price_input": f"{price:.2f}",
            "price_display": format_shekel_price(price),
            "is_yearly": is_yearly,
            "has_discount": has_discount,
            "regular_price_display": regular_price_display,
            "savings_display": savings_display,
            "discount_footnote": discount_footnote,
            "monthly_equivalent_display": monthly_equivalent_display,
        })

    return plans


def is_valid_phone_number(phone_number):
    if not phone_number or len(phone_number) > 20:
        return False
    allowed_characters = set("0123456789+-() ")
    if any(character not in allowed_characters for character in phone_number):
        return False
    digit_count = sum(character.isdigit() for character in phone_number)
    return 7 <= digit_count <= 15


def get_sunday_based_weekday(parsed_date):
    return (parsed_date.weekday() + 1) % 7


def parse_special_training_form(form):
    name = form.get("name", "").strip()
    raw_difficulty = form.get("difficulty", "").strip()
    raw_max_participants = form.get("max_participants", "").strip()
    raw_price = form.get("price", "").strip()

    if not name or not raw_difficulty or not raw_max_participants or not raw_price:
        return None, "Please fill in the training name, difficulty, max participants, and price."
    if len(name) > 100:
        return None, "Training name must be 100 characters or fewer."

    try:
        difficulty = int(raw_difficulty)
    except ValueError:
        return None, "Difficulty must be a whole number between 1 and 5."
    if not 1 <= difficulty <= 5:
        return None, "Difficulty must be a whole number between 1 and 5."

    try:
        max_participants = int(raw_max_participants)
    except ValueError:
        return None, "Max participants must be a whole number between 1 and 20."
    if not 1 <= max_participants <= 20:
        return None, "Max participants must be a whole number between 1 and 20."

    try:
        price = float(raw_price)
    except ValueError:
        return None, "Price must be a valid positive number greater than 0."
    if not math.isfinite(price) or price <= 0:
        return None, "Price must be a valid positive number greater than 0."

    if price > MAX_PRICE:
        return None, "Price is too high."

    return {
        "name": name,
        "difficulty": difficulty,
        "max_participants": max_participants,
        "price": round(price, 2),
    }, None


def parse_certification_names(form):
    return {
        name.strip()
        for name in form.getlist("certification_names")
        if name and name.strip()
    }


def get_admin_dashboard_data(connection):
    today = date.today().isoformat()

    pending_rows = connection.execute(
        """
        SELECT
            trainee_id, email, phone_number, birth_date,
            first_name, last_name, registration_date, city,
            street, house_number, has_signed_health_declaration
        FROM Trainee
        WHERE is_approved_by_manager = 0
        ORDER BY registration_date ASC, trainee_id ASC
        """
    ).fetchall()

    pending_users = []
    for row in pending_rows:
        full_name = " ".join(part for part in (row["first_name"], row["last_name"]) if part)
        street_line = " ".join(part for part in (row["street"], row["house_number"]) if part)
        address = ", ".join(part for part in (street_line, row["city"]) if part)
        pending_users.append({
            "id": row["trainee_id"],
            "full_name": full_name or "Not provided",
            "id_number": row["trainee_id"] or "Not provided",
            "email": row["email"],
            "phone_number": row["phone_number"] or "Not provided",
            "birthdate": format_display_date(row["birth_date"]) or "Not provided",
            "address": address or "Not provided",
            "registration_date": format_display_date(row["registration_date"]) or "Not recorded",
            "health_declaration_signed": bool(row["has_signed_health_declaration"]),
        })

    approved_trainee_count = connection.execute(
        "SELECT COUNT(*) AS cnt FROM Trainee WHERE is_approved_by_manager = 1"
    ).fetchone()["cnt"]

    training_rows = connection.execute(
        """
        SELECT
            sw.workout_name,
            sw.registration_price,
            sw.difficulty_level,
            sw.max_participants,
            COUNT(t.trainer_id) AS certified_active_count
        FROM Special_Workout sw
        LEFT JOIN Trainer_Certification tc ON tc.workout_name = sw.workout_name
        LEFT JOIN Trainer t ON t.trainer_id = tc.trainer_id AND t.removal_date IS NULL
        GROUP BY sw.workout_name, sw.registration_price, sw.difficulty_level, sw.max_participants
        ORDER BY LOWER(sw.workout_name) ASC
        """
    ).fetchall()
    special_trainings = [
        {
            "name": row["workout_name"],
            "slug": f"{slugify_identifier(row['workout_name'])}-{idx}",
            "price": float(row["registration_price"]),
            "price_input": f"{float(row['registration_price']):.2f}",
            "price_display": f"₪{float(row['registration_price']):,.2f}",
            "difficulty": int(row["difficulty_level"]),
            "max_participants": int(row["max_participants"]),
            "certified_active_count": int(row["certified_active_count"]),
        }
        for idx, row in enumerate(training_rows)
    ]

    cert_rows = connection.execute(
        """
        SELECT tc.trainer_id, sw.workout_name
        FROM Trainer_Certification tc
        JOIN Special_Workout sw ON sw.workout_name = tc.workout_name
        ORDER BY LOWER(sw.workout_name) ASC
        """
    ).fetchall()
    trainer_certs = {}
    for row in cert_rows:
        trainer_certs.setdefault(row["trainer_id"], []).append({
            "name": row["workout_name"],
        })

    upcoming_count_rows = connection.execute(
        """
        SELECT trainer_id, COUNT(*) AS cnt
        FROM Workout
        WHERE workout_date >= ?
        GROUP BY trainer_id
        """,
        (today,),
    ).fetchall()
    upcoming_counts = {row["trainer_id"]: int(row["cnt"]) for row in upcoming_count_rows}

    trainer_rows = connection.execute(
        """
        SELECT trainer_id, first_name, last_name, birth_date, phone_number, removal_date
        FROM Trainer
        ORDER BY removal_date IS NOT NULL ASC, LOWER(first_name) ASC, LOWER(last_name) ASC
        """
    ).fetchall()

    active_trainers = []
    removed_trainers = []
    for row in trainer_rows:
        certs = trainer_certs.get(row["trainer_id"], [])
        cert_names = {cert["name"] for cert in certs}
        birth_iso = to_iso_date(row["birth_date"])
        trainer_info = {
            "id": row["trainer_id"],
            "id_number": row["trainer_id"],
            "full_name": f"{row['first_name']} {row['last_name']}".strip(),
            "birthdate": format_display_date(row["birth_date"]) or birth_iso,
            "phone_number": row["phone_number"],
            "removal_date": format_display_date(row["removal_date"]) if row["removal_date"] else None,
            "certifications": certs,
            "certification_names": cert_names,
            "certification_names_json": json.dumps(sorted(cert_names)),
            "upcoming_workouts_count": upcoming_counts.get(row["trainer_id"], 0),
        }
        if row["removal_date"] is None:
            active_trainers.append(trainer_info)
        else:
            removed_trainers.append(trainer_info)

    raw_slots = connection.execute(
        """
        SELECT day_of_week, start_time, workout_type
        FROM Fixed_Slot
        """
    ).fetchall()
    weekly_slots = sorted(
        (
            {
                "key": f"{row['day_of_week']}|{format_time_hhmmss(row['start_time'])}",
                "day_of_week": DAY_NAME_TO_SUNDAY_INDEX.get(row["day_of_week"], 0),
                "day_name": row["day_of_week"],
                "start_time": format_time_hhmm(row["start_time"]),
                "raw_start_time": format_time_hhmmss(row["start_time"]),
                "end_time": compute_end_time_hhmm(row["start_time"]),
                "workout_type": row["workout_type"].lower(),
            }
            for row in raw_slots
        ),
        key=lambda item: (item["day_of_week"], item["raw_start_time"]),
    )

    workout_rows = connection.execute(
        """
        SELECT
            w.workout_date,
            w.day_of_week,
            w.start_time,
            w.workout_name,
            w.trainer_id,
            fs.workout_type,
            sw.difficulty_level AS special_training_difficulty,
            t.first_name AS trainer_first_name,
            t.last_name AS trainer_last_name,
            t.removal_date AS trainer_removal_date,
            m.first_name AS admin_first_name,
            m.last_name AS admin_last_name
        FROM Workout w
        JOIN Fixed_Slot fs
            ON fs.day_of_week = w.day_of_week AND fs.start_time = w.start_time
        JOIN Trainer t ON t.trainer_id = w.trainer_id
        JOIN Manager m ON m.manager_id = w.manager_id
        LEFT JOIN Special_Workout sw ON sw.workout_name = w.workout_name
        WHERE w.workout_date >= ?
        ORDER BY w.workout_date ASC, w.start_time ASC
        """,
        (today,),
    ).fetchall()

    upcoming_workouts = []
    for row in workout_rows:
        workout_type = row["workout_type"].lower()
        if workout_type == "special" and row["workout_name"]:
            eligible_trainers = [
                trainer
                for trainer in active_trainers
                if row["workout_name"] in trainer["certification_names"]
            ]
        else:
            eligible_trainers = active_trainers

        start_hhmmss = format_time_hhmmss(row["start_time"])
        start_hhmm = format_time_hhmm(start_hhmmss)
        end_hhmm = compute_end_time_hhmm(start_hhmmss)
        upcoming_workouts.append({
            "workout_date_iso": to_iso_date(row["workout_date"]),
            "raw_start_time": start_hhmmss,
            "workout_date": format_display_date(row["workout_date"]),
            "day_name": row["day_of_week"],
            "time_range": f"{start_hhmm}–{end_hhmm}",
            "workout_type": workout_type,
            "special_training_name": row["workout_name"],
            "special_training_difficulty": row["special_training_difficulty"],
            "trainer_id": row["trainer_id"],
            "trainer_name": f"{row['trainer_first_name']} {row['trainer_last_name']}".strip(),
            "trainer_removed": row["trainer_removal_date"] is not None,
            "assigned_by": f"{row['admin_first_name']} {row['admin_last_name']}".strip(),
            "eligible_trainers": eligible_trainers,
        })

    membership_plans = get_membership_plans_data(connection)

    return {
        "pending_users": pending_users,
        "approved_trainee_count": approved_trainee_count,
        "special_trainings": special_trainings,
        "membership_plans": membership_plans,
        "active_trainers": active_trainers,
        "removed_trainers": removed_trainers,
        "weekly_slots": weekly_slots,
        "upcoming_workouts": upcoming_workouts,
        "today_iso": today,
    }


def get_membership_summary(connection, user):
    today = date.today().isoformat()
    current_purchase = connection.execute(
        """
        SELECT plan_name, start_date, end_date, purchase_date, actual_amount_paid
        FROM Purchase
        WHERE trainee_id = ? AND start_date <= ? AND end_date >= ?
        ORDER BY end_date DESC, purchase_date DESC
        LIMIT 1
        """,
        (user["id"], today, today),
    ).fetchone()

    latest_purchase = current_purchase
    if latest_purchase is None:
        latest_purchase = connection.execute(
            """
            SELECT plan_name, start_date, end_date, purchase_date, actual_amount_paid
            FROM Purchase
            WHERE trainee_id = ?
            ORDER BY end_date DESC, purchase_date DESC
            LIMIT 1
            """,
            (user["id"],),
        ).fetchone()

    latest_start_iso = to_iso_date(latest_purchase["start_date"]) if latest_purchase is not None else ""
    latest_end_iso = to_iso_date(latest_purchase["end_date"]) if latest_purchase is not None else ""

    health_signed = bool(user["health_declaration_signed"])
    if health_signed and current_purchase is not None:
        effective_status = "Active"
        status_variant = "active"
        status_note = "Your health declaration is signed and your membership covers today."
    elif current_purchase is not None:
        effective_status = "Inactive"
        status_variant = "inactive"
        status_note = (
            "You have a purchase covering today, but your health declaration "
            "must be signed to activate your membership."
        )
    elif latest_purchase is not None and latest_end_iso < today:
        effective_status = "Expired"
        status_variant = "expired"
        status_note = "Your latest membership period has ended."
    elif latest_purchase is not None and latest_start_iso > today:
        effective_status = "Inactive"
        status_variant = "inactive"
        status_note = (
            f"Your upcoming membership starts on "
            f"{format_display_date(latest_purchase['start_date'])}."
        )
    else:
        effective_status = "Inactive"
        status_variant = "inactive"
        status_note = (
            "Active status requires a signed health declaration and a purchase covering today."
        )

    purchase_details = None
    if latest_purchase is not None:
        purchase_details = {
            "plan_name": latest_purchase["plan_name"],
            "start_date": format_display_date(latest_purchase["start_date"]),
            "end_date": format_display_date(latest_purchase["end_date"]),
            "purchase_date": format_display_date(latest_purchase["purchase_date"]),
            "amount_paid": f"₪{float(latest_purchase['actual_amount_paid']):,.2f}",
            "is_current": current_purchase is not None,
        }

    return {
        "effective_status": effective_status,
        "status_variant": status_variant,
        "status_note": status_note,
        "purchase": purchase_details,
    }


ADMIN_SECTIONS = {
    "pending-users": {
        "nav_id": "admin_approvals",
        "title": "Users Awaiting Approval",
        "short_label": "Approvals",
    },
    "trainers": {
        "nav_id": "admin_trainers",
        "title": "Trainers & Certifications",
        "short_label": "Trainers",
    },
    "workout-assignments": {
        "nav_id": "admin_schedule",
        "title": "Assign Trainers to Workout Slots",
        "short_label": "Schedule",
    },
    "special-trainings": {
        "nav_id": "admin_catalog",
        "title": "Special Trainings Catalog",
        "short_label": "Catalog",
    },
    "membership-plans": {
        "nav_id": "admin_pricing",
        "title": "Membership Plans & Pricing",
        "short_label": "Pricing",
    },
}


def admin_section_redirect(section_key):
    return_section = request.form.get("return_section", "").strip()
    if return_section in ADMIN_SECTIONS:
        return redirect(url_for("trainee_profile", section=return_section))
    return redirect(url_for("trainee_profile") + f"#{section_key}")


# Links in the avatar dropdown; each is still filtered by the button's allowed_roles.
ACCOUNT_MENU_ITEMS = ("profile", "my_schedule", "admin_console", "purchase", "change_password", "icon")

PAGE_NAV_CONFIG = {
    "home": {
        "guest": {
            "nav": ("home", "workouts"),
            "actions": ("login", "register"),
            "active": "home",
        },
        "trainee_pending": {
            "nav": ("home", "workouts", "profile"),
            "actions": ("logout",),
            "active": "home",
        },
        "trainee_approved": {
            "nav": ("home", "workouts", "my_schedule", "profile", "purchase"),
            "actions": ("logout",),
            "active": "home",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_trainers", "admin_console", "admin_reports"),
            "actions": ("logout",),
            "active": "home",
        },
    },
    "workouts": {
        "guest": {
            "nav": ("home", "workouts"),
            "actions": ("login", "register"),
            "active": "workouts",
        },
        "trainee_pending": {
            "nav": ("home", "workouts", "profile"),
            "actions": ("logout",),
            "active": "workouts",
        },
        "trainee_approved": {
            "nav": ("home", "workouts", "my_schedule", "profile", "purchase"),
            "actions": ("logout",),
            "active": "workouts",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_trainers", "admin_console", "admin_reports"),
            "actions": ("logout",),
            "active": "workouts",
        },
    },
    "login": {
        "guest": {
            "nav": ("home", "workouts"),
            "actions": ("register",),
            "active": None,
        },
    },
    "register": {
        "guest": {
            "nav": ("home", "workouts"),
            "actions": ("login",),
            "active": None,
        },
    },
    "profile": {
        "trainee_pending": {
            "nav": ("home", "workouts", "profile"),
            "actions": ("logout",),
            "active": "profile",
        },
        "trainee_approved": {
            "nav": ("home", "workouts", "my_schedule", "profile", "purchase"),
            "actions": ("logout",),
            "active": "profile",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_approvals", "admin_trainers", "admin_schedule", "admin_catalog", "admin_pricing", "admin_reports"),
            "actions": ("logout",),
            "active": None,
        },
    },
    "change_password": {
        "trainee_pending": {
            "nav": ("home", "profile", "change_password"),
            "actions": ("logout",),
            "active": "change_password",
        },
        "trainee_approved": {
            "nav": ("home", "profile", "change_password"),
            "actions": ("logout",),
            "active": "change_password",
        },
        "admin": {
            "nav": ("home", "admin_console", "admin_reports", "change_password"),
            "actions": ("logout",),
            "active": "change_password",
        },
    },
    "purchase": {
        "trainee_approved": {
            "nav": ("home", "workouts", "my_schedule", "profile", "purchase"),
            "actions": ("logout",),
            "active": "purchase",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_console", "admin_reports", "purchase"),
            "actions": ("logout",),
            "active": "purchase",
        },
        "trainee_pending": {
            "nav": ("home", "workouts", "profile"),
            "actions": ("logout",),
            "active": None,
        },
    },
    "trainee_dashboard": {
        "trainee_pending": {
            "nav": ("home", "workouts", "profile"),
            "actions": ("logout",),
            "active": None,
        },
        "trainee_approved": {
            "nav": ("home", "workouts", "my_schedule", "profile", "purchase"),
            "actions": ("logout",),
            "active": None,
        },
        "admin": {
            "nav": ("home", "workouts", "admin_console", "admin_reports"),
            "actions": ("logout",),
            "active": None,
        },
    },
    "trainee_schedule": {
        "trainee_pending": {
            "nav": ("home", "workouts", "profile"),
            "actions": ("logout",),
            "active": "workouts",
        },
        "trainee_approved": {
            "nav": ("home", "workouts", "my_schedule", "profile", "purchase"),
            "actions": ("logout",),
            "active": "my_schedule",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_schedule", "admin_console", "admin_reports"),
            "actions": ("logout",),
            "active": "admin_schedule",
        },
    },
    "admin_approvals": {
        "admin": {
            "nav": ("home", "admin_approvals", "admin_trainers", "admin_schedule", "admin_catalog"),
            "actions": ("logout",),
            "active": "admin_approvals",
        },
    },
    "admin_catalog": {
        "admin": {
            "nav": ("home", "admin_approvals", "admin_trainers", "admin_schedule", "admin_catalog"),
            "actions": ("logout",),
            "active": "admin_catalog",
        },
    },
    "admin_reports": {
        "admin": {
            "nav": ("home", "workouts", "admin_trainers", "admin_console", "admin_reports"),
            "actions": ("logout",),
            "active": "admin_reports",
        },
    },
    "admin_schedule": {
        "admin": {
            "nav": ("home", "admin_approvals", "admin_trainers", "admin_schedule", "admin_catalog"),
            "actions": ("logout",),
            "active": "admin_schedule",
        },
    },
}

# These pages keep the homepage buttons, with none of them marked as the current page.
for page in ("help", "icon"):
    PAGE_NAV_CONFIG[page] = {
        role: {**rule, "active": None} for role, rule in PAGE_NAV_CONFIG["home"].items()
    }


def get_user_nav_role(user):
    if user is None:
        return "guest"
    if user["role"] == "admin":
        return "admin"
    if user["approved"]:
        return "trainee_approved"
    return "trainee_pending"


def build_nav_button_catalog(page_id):
    on_profile_page = page_id == "profile"
    profile_url = url_for("trainee_profile")
    all_roles = {"guest", "trainee_pending", "trainee_approved", "admin"}
    authenticated_roles = {"trainee_pending", "trainee_approved", "admin"}
    trainee_roles = {"trainee_pending", "trainee_approved"}

    return {
        "home": {
            "id": "home",
            "label": "Home",
            "href": url_for("home"),
            "icon": "home",
            "variant": "nav",
            "method": "get",
            "allowed_roles": all_roles,
        },
        "workouts": {
            "id": "workouts",
            "label": "Workouts",
            "href": url_for("workouts"),
            "icon": "schedule",
            "variant": "nav",
            "method": "get",
            "allowed_roles": all_roles,
        },
        "my_schedule": {
            "id": "my_schedule",
            "label": "My Schedule",
            "short_label": "Schedule",
            "href": url_for("trainee_schedule"),
            "icon": "checklist",
            "variant": "nav",
            "method": "get",
            "allowed_roles": {"trainee_approved"},
        },
        "profile": {
            "id": "profile",
            "label": "My Profile",
            "short_label": "Profile",
            "href": profile_url,
            "icon": "profile",
            "variant": "nav",
            "method": "get",
            "allowed_roles": trainee_roles,
        },
        "purchase": {
            "id": "purchase",
            "label": "Membership",
            "href": url_for("trainee_purchase"),
            "icon": "membership",
            "variant": "nav",
            "method": "get",
            "allowed_roles": {"trainee_approved", "admin"},
        },
        "change_password": {
            "id": "change_password",
            "label": "Password",
            "href": url_for("change_password"),
            "icon": "password",
            "variant": "nav",
            "method": "get",
            "allowed_roles": authenticated_roles,
        },
        "icon": {
            "id": "icon",
            "label": "Icon",
            "href": url_for("icon_page"),
            "icon": "horseshoe",
            "variant": "nav",
            "method": "get",
            "allowed_roles": authenticated_roles,
        },
        "admin_console": {
            "id": "admin_console",
            "label": "Admin Console",
            "short_label": "Console",
            "href": profile_url,
            "icon": "shield",
            "variant": "nav",
            "method": "get",
            "allowed_roles": {"admin"},
        },
        "admin_approvals": {
            "id": "admin_approvals",
            "label": "Approvals",
            "href": url_for("trainee_profile", section="pending-users"),
            "icon": "approvals",
            "variant": "nav",
            "method": "get",
            "section_id": "pending-users",
            "allowed_roles": {"admin"},
        },
        "admin_trainers": {
            "id": "admin_trainers",
            "label": "Trainers",
            "href": url_for("trainee_profile", section="trainers"),
            "icon": "trainers",
            "variant": "nav",
            "method": "get",
            "section_id": "trainers",
            "allowed_roles": {"admin"},
        },
        "admin_schedule": {
            "id": "admin_schedule",
            "label": "Schedule",
            "href": url_for("trainee_profile", section="workout-assignments"),
            "icon": "schedule",
            "variant": "nav",
            "method": "get",
            "section_id": "workout-assignments",
            "allowed_roles": {"admin"},
        },
        "admin_catalog": {
            "id": "admin_catalog",
            "label": "Catalog",
            "href": url_for("trainee_profile", section="special-trainings"),
            "icon": "catalog",
            "variant": "nav",
            "method": "get",
            "section_id": "special-trainings",
            "allowed_roles": {"admin"},
        },
        "admin_pricing": {
            "id": "admin_pricing",
            "label": "Pricing",
            "href": url_for("trainee_profile", section="membership-plans"),
            "icon": "membership",
            "variant": "nav",
            "method": "get",
            "section_id": "membership-plans",
            "allowed_roles": {"admin"},
        },
        "admin_reports": {
            "id": "admin_reports",
            "label": "Reports",
            "href": url_for("admin_special_workouts_report"),
            "icon": "reports",
            "variant": "nav",
            "method": "get",
            "allowed_roles": {"admin"},
        },
        "login": {
            "id": "login",
            "label": "Log in",
            "href": url_for("login"),
            "icon": "login",
            "variant": "secondary",
            "method": "get",
            "allowed_roles": {"guest"},
        },
        "register": {
            "id": "register",
            "label": "Get Started",
            "href": url_for("register"),
            "icon": "register",
            "variant": "cta",
            "method": "get",
            "allowed_roles": {"guest"},
        },
        "logout": {
            "id": "logout",
            "label": "Log out",
            "href": url_for("logout"),
            "icon": None,
            "variant": "secondary",
            "method": "post",
            "allowed_roles": authenticated_roles,
        },
    }


def get_page_navigation(
    page_id,
    nav_buttons=None,
    action_buttons=None,
    active_button="__default__",
):
    user = get_current_user()
    user_role = get_user_nav_role(user)
    page_rules = PAGE_NAV_CONFIG.get(page_id, {})
    role_rule = page_rules.get(user_role)
    if role_rule is None:
        role_rule = {
            "nav": ("home",),
            "actions": ("login", "register") if user_role == "guest" else ("logout",),
            "active": None,
        }

    selected_nav_ids = role_rule["nav"] if nav_buttons is None else tuple(nav_buttons)
    selected_action_ids = role_rule["actions"] if action_buttons is None else tuple(action_buttons)
    resolved_active = role_rule["active"] if active_button == "__default__" else active_button

    # On the Admin Console, pressing a specific section button shows only that table
    # and adds the "Admin Console" button to return to the full all-data view.
    if page_id == "profile" and user_role == "admin" and nav_buttons is None:
        raw_section = request.args.get("section", "").strip()
        if raw_section in ADMIN_SECTIONS:
            selected_nav_ids = (
                "home",
                "workouts",
                "admin_console",
                "admin_approvals",
                "admin_trainers",
                "admin_schedule",
                "admin_catalog",
                "admin_pricing",
                "admin_reports",
            )
            if active_button == "__default__":
                resolved_active = ADMIN_SECTIONS[raw_section]["nav_id"]

    catalog = build_nav_button_catalog(page_id)

    def resolve_items(item_ids):
        items = []
        for item_id in item_ids:
            definition = catalog.get(item_id)
            if definition is None or user_role not in definition["allowed_roles"]:
                continue
            item = {
                key: value
                for key, value in definition.items()
                if key != "allowed_roles"
            }
            item["active"] = item_id == resolved_active
            items.append(item)
        return items

    return {
        "page_id": page_id,
        "brand_href": url_for("home"),
        "nav_items": resolve_items(selected_nav_ids),
        "action_items": resolve_items(selected_action_ids),
        "account_items": resolve_items(ACCOUNT_MENU_ITEMS),
        "show_role_badge": user_role == "admin",
        "role_label": "Admin" if user_role == "admin" else None,
    }


@app.context_processor
def inject_template_context():
    user = get_current_user()
    return {
        "current_user": user,
        "user_icon": get_icon(app.config["USER_ICONS_FILE"], user["id"]) if user else None,
        "is_admin": bool(user and user["role"] == "admin"),
        "get_page_navigation": get_page_navigation,
    }


@app.route("/")
def home():
    return render_template("base.html")


@app.route("/help")
def help_guide():
    return render_template("help.html")


@app.route("/icon", methods=["GET", "POST"])
@login_required
def icon_page():
    if request.method == "POST":
        image = request.form.get("icon", "")
        if image not in HORSES:
            flash("Please choose one of the horses.", "error")
        else:
            save_icon(app.config["USER_ICONS_FILE"], get_current_user()["id"], image)
            flash("Your icon has been updated.", "success")
        return redirect(url_for("icon_page"))
    return render_template("icon.html", horses=HORSES)


# Messages shown above the login and sign-up forms: (text, category).
AUTH_MESSAGES = {
    "missing_fields": ("Enter your email and password.", "error"),
    "invalid_credentials": ("Invalid email or password.", "error"),
    "account_created": (
        "Your account has been created and is awaiting administrator approval. "
        "You can log in now to view your profile.",
        "success",
    ),
    "account_exists": ("An account with that ID number or email already exists.", "error"),
    "field_too_long": ("One or more fields are too long.", "error"),
    "invalid_birthdate": ("Enter a valid birthdate that is not in the future.", "error"),
    "invalid_email": ("Enter a valid email address.", "error"),
    "invalid_id": ("The ID number must be 9 characters or fewer.", "error"),
    "invalid_phone": ("Enter a valid phone number (7 to 15 digits).", "error"),
    "password_too_short": ("Your password must be at least 8 characters.", "error"),
    "required_fields": ("Please complete all required fields.", "error"),
}


def redirect_with_message(endpoint, message_key):
    flash(*AUTH_MESSAGES[message_key])
    return redirect(url_for(endpoint))


@app.route("/login.html", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and get_current_user() is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().casefold()
        password = request.form.get("password", "")

        if not email or not password:
            return redirect_with_message("login", "missing_fields")

        matched_id = None
        matched_role = None
        stored_password = None

        with closing(get_connection(app.config["DATABASE"])) as connection:
            manager = connection.execute(
                "SELECT manager_id, password FROM Manager WHERE email = ?",
                (email,),
            ).fetchone()
            if manager is not None:
                matched_id = manager["manager_id"]
                matched_role = "admin"
                stored_password = manager["password"]
            else:
                trainee = connection.execute(
                    "SELECT trainee_id, password FROM Trainee WHERE email = ?",
                    (email,),
                ).fetchone()
                if trainee is not None:
                    matched_id = trainee["trainee_id"]
                    matched_role = "trainee"
                    stored_password = trainee["password"]

        if matched_id is None or not verify_password(stored_password, password):
            return redirect_with_message("login", "invalid_credentials")

        session.clear()
        session["user_id"] = matched_id
        session["user_role"] = matched_role
        return redirect(url_for("home"))

    return render_template("login.html")


@app.route("/register.html", methods=["GET", "POST"])
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET" and get_current_user() is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        id_number = request.form.get("id_number", "").strip()
        email = request.form.get("email", "").strip().casefold()
        password = request.form.get("password", "")
        phone_number = request.form.get("phone_number", "").strip()
        birthdate = request.form.get("birthdate", "").strip()
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        city = request.form.get("city", "").strip()
        street = request.form.get("street", "").strip()
        house_number = request.form.get("house_number", "").strip()
        health_declaration_signed = int(
            request.form.get("health_declaration_signed") == "1"
        )

        if not all((
            id_number, email, password, phone_number, birthdate,
            first_name, last_name, city, street, house_number,
        )):
            return redirect_with_message("register", "required_fields")
        if len(id_number) > 9:
            return redirect_with_message("register", "invalid_id")
        if not email or "@" not in email or any(character.isspace() for character in email):
            return redirect_with_message("register", "invalid_email")
        if len(email) > 255:
            return redirect_with_message("register", "field_too_long")
        if len(password) < 8:
            return redirect_with_message("register", "password_too_short")
        if not is_valid_phone_number(phone_number):
            return redirect_with_message("register", "invalid_phone")
        if any(len(value) > 50 for value in (first_name, last_name)):
            return redirect_with_message("register", "field_too_long")
        if any(len(value) > 100 for value in (city, street)):
            return redirect_with_message("register", "field_too_long")
        if len(house_number) > 10:
            return redirect_with_message("register", "field_too_long")
        try:
            parsed_birthdate = date.fromisoformat(birthdate)
        except ValueError:
            return redirect_with_message("register", "invalid_birthdate")
        if parsed_birthdate > date.today():
            return redirect_with_message("register", "invalid_birthdate")

        is_configured_admin = email in app.config["ADMIN_EMAILS"]

        try:
            with closing(get_connection(app.config["DATABASE"])) as connection:
                existing_email = (
                    connection.execute(
                        "SELECT 1 AS found FROM Manager WHERE email = ?",
                        (email,),
                    ).fetchone()
                    or connection.execute(
                        "SELECT 1 AS found FROM Trainee WHERE email = ?",
                        (email,),
                    ).fetchone()
                )
                if existing_email is not None:
                    return redirect_with_message("register", "account_exists")

                if is_configured_admin:
                    connection.execute(
                        """
                        INSERT INTO Manager (
                            manager_id, email, password, birth_date,
                            first_name, last_name, phone_number
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            id_number,
                            email,
                            generate_password_hash(password),
                            birthdate,
                            first_name,
                            last_name,
                            phone_number,
                        ),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO Trainee (
                            trainee_id, email, password, birth_date,
                            first_name, last_name, phone_number, registration_date,
                            city, street, house_number,
                            is_approved_by_manager, has_signed_health_declaration
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            id_number,
                            email,
                            generate_password_hash(password),
                            birthdate,
                            first_name,
                            last_name,
                            phone_number,
                            date.today().isoformat(),
                            city,
                            street,
                            house_number,
                            health_declaration_signed,
                        ),
                    )
                connection.commit()
        except sqlite3.IntegrityError:
            return redirect_with_message("register", "account_exists")

        # The icon is kept outside the database, so it is saved only once the user exists.
        icon = request.form.get("icon", "")
        if icon in HORSES:
            try:
                save_icon(app.config["USER_ICONS_FILE"], id_number, icon)
            except (OSError, ValueError):
                # The account is ready; the user can still choose an icon after logging in.
                app.logger.exception("Could not save the icon chosen at sign-up")
        return redirect_with_message("login", "account_created")

    return render_template("register.html", horses=HORSES)


@app.route("/profile")
def profile_redirect():
    return redirect(url_for("trainee_profile"))


@app.route("/trainee/profile")
@login_required
def trainee_profile():
    user = get_current_user()
    full_name = " ".join(part for part in (user["first_name"], user["last_name"]) if part)
    phone_numbers = [
        number.strip()
        for number in user["phone_number"].split(",")
        if number.strip()
    ]
    street_line = " ".join(part for part in (user["street"], user["house_number"]) if part)
    address = ", ".join(part for part in (street_line, user["city"]) if part)

    profile_details = {
        "full_name": full_name or "Not provided",
        "id_number": user["id_number"] or "Not provided",
        "email": user["email"],
        "phone_numbers": phone_numbers,
        "birthdate": format_display_date(user["birth_date"]) or "Not provided",
        "address": address or "Not provided",
        "registration_date": format_display_date(user["registration_date"]) or "Not recorded",
        "approved": bool(user["approved"]),
        "health_declaration_signed": bool(user["health_declaration_signed"]),
        "role": user["role"],
    }

    with closing(get_connection(app.config["DATABASE"])) as connection:
        if user["role"] == "admin":
            admin_data = get_admin_dashboard_data(connection)
            raw_section = request.args.get("section", "").strip()
            active_section = raw_section if raw_section in ADMIN_SECTIONS else None
            active_section_meta = ADMIN_SECTIONS.get(active_section)
            return render_template(
                "trainee/profile.html",
                profile=profile_details,
                membership=None,
                admin_data=admin_data,
                active_section=active_section,
                active_section_meta=active_section_meta,
            )
        membership = get_membership_summary(connection, user)

    return render_template(
        "trainee/profile.html",
        profile=profile_details,
        membership=membership,
        admin_data=None,
        active_section=None,
        active_section_meta=None,
    )


app.add_template_filter(format_shekel_price, "shekels")


def format_month_label(month):
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


app.add_template_filter(format_month_label, "month_label")


# The reports in the order they are shown, on the reports pages and in the Admin Console.
REPORTS = (
    {"id": "special-workouts", "label": "Special Workouts", "endpoint": "admin_special_workouts_report",
     "sheets": special_workouts_sheets},
    {"id": "monthly-income", "label": "Monthly Income", "endpoint": "admin_reports", "sheets": income_sheets},
    {"id": "best-trainer", "label": "Best Trainer", "endpoint": "admin_best_trainer_report",
     "sheets": best_trainer_sheets},
    {"id": "new-members", "label": "New Members", "endpoint": "admin_new_members_report",
     "sheets": new_members_sheets},
)
app.jinja_env.globals["reports"] = REPORTS


@app.route("/admin/reports/<report_id>/excel")
@admin_required
def admin_download_report(report_id):
    report = next((item for item in REPORTS if item["id"] == report_id), None)
    if report is None:
        abort(404)
    now = datetime.now()
    with closing(get_connection(app.config["DATABASE"])) as connection:
        sheets = report["sheets"](connection, now, WORKOUT_DURATION_MINUTES)
    return send_file(
        build_workbook(sheets),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"fittau-{report_id}-{now:%Y-%m-%d}.xlsx",
        max_age=0,
    )


@app.route("/admin/reports")
@admin_required
def admin_reports():
    current_month = date.today().strftime("%Y-%m")
    selected_type = request.args.get("type", "")
    if selected_type not in INCOME_TYPES:
        selected_type = None
    sort = request.args.get("sort", "")
    if sort not in BUYER_ORDERS:
        sort = "paid"

    with closing(get_connection(app.config["DATABASE"])) as connection:
        months = get_income_months(connection, current_month)
        month = request.args.get("month", "")
        if month not in months:
            month = current_month
        report = get_income_report(connection, month, selected_type, sort)

    return render_template(
        "admin/reports.html",
        report=report,
        sort=sort,
        month=month,
        month_label=format_month_label(month),
        months=[(value, format_month_label(value)) for value in months],
    )


@app.route("/admin/reports/special-workouts")
@admin_required
def admin_special_workouts_report():
    current_year = date.today().strftime("%Y")
    with closing(get_connection(app.config["DATABASE"])) as connection:
        years = get_special_workout_years(connection, current_year)
        year = request.args.get("year", "")
        if year not in years:
            year = current_year
        report = get_special_workouts_report(
            connection, year, request.args.get("month"), request.args.get("workout")
        )

    selected = report["selected"]
    return render_template(
        "admin/special_workouts_report.html",
        report=report,
        selected=selected,
        selected_month=selected["month"] if selected else None,
        year=year,
        years=years,
    )


@app.route("/admin/reports/best-trainer")
@admin_required
def admin_best_trainer_report():
    now = datetime.now()
    with closing(get_connection(app.config["DATABASE"])) as connection:
        months = get_taught_months(connection, now, WORKOUT_DURATION_MINUTES)
        month = request.args.get("month", "")
        if month not in months:
            month = now.strftime("%Y-%m")
        report = get_best_trainer_report(
            connection, month, now, WORKOUT_DURATION_MINUTES, request.args.get("trainer")
        )

    return render_template(
        "admin/best_trainer_report.html", report=report, month=month, months=months
    )


@app.route("/admin/reports/new-members")
@admin_required
def admin_new_members_report():
    current_year = date.today().strftime("%Y")
    with closing(get_connection(app.config["DATABASE"])) as connection:
        years = get_new_member_years(connection, current_year)
        year = request.args.get("year", "")
        if year not in years:
            year = current_year
        report = get_new_members_report(connection, year, request.args.get("month"))

    return render_template(
        "admin/new_members_report.html", report=report, selected=report["selected"], year=year, years=years
    )


@app.route("/admin/users/<trainee_id>/approve", methods=["POST"])
@admin_required
def admin_approve_user(trainee_id):
    with closing(get_connection(app.config["DATABASE"])) as connection:
        target = connection.execute(
            """
            SELECT trainee_id, first_name, last_name, email, is_approved_by_manager
            FROM Trainee
            WHERE trainee_id = ?
            """,
            (trainee_id,),
        ).fetchone()
        if target is None:
            flash("Trainee account not found.", "error")
            return admin_section_redirect("pending-users")
        if target["is_approved_by_manager"]:
            flash(f"{target['email']} is already approved.", "success")
            return admin_section_redirect("pending-users")

        connection.execute(
            "UPDATE Trainee SET is_approved_by_manager = 1 WHERE trainee_id = ?",
            (trainee_id,),
        )
        connection.commit()

    target_name = " ".join(part for part in (target["first_name"], target["last_name"]) if part)
    flash(f"Approved {target_name or target['email']} ({target['email']}).", "success")
    return admin_section_redirect("pending-users")


@app.route("/admin/users/<trainee_id>/decline", methods=["POST"])
@admin_required
def admin_decline_user(trainee_id):
    with closing(get_connection(app.config["DATABASE"])) as connection:
        target = connection.execute(
            "SELECT first_name, last_name, email FROM Trainee WHERE trainee_id = ?",
            (trainee_id,),
        ).fetchone()
        if target is None:
            flash("Trainee account not found.", "error")
            return admin_section_redirect("pending-users")

        # Declining deletes the sign-up, so it only ever applies to accounts still pending.
        try:
            declined = connection.execute(
                "DELETE FROM Trainee WHERE trainee_id = ? AND is_approved_by_manager = 0",
                (trainee_id,),
            ).rowcount
            connection.commit()
        except sqlite3.IntegrityError:
            flash(f"{target['email']} has purchases or workouts on file and cannot be declined.", "error")
            return admin_section_redirect("pending-users")

    if not declined:
        flash(f"{target['email']} is already approved and cannot be declined.", "error")
        return admin_section_redirect("pending-users")

    target_name = " ".join(part for part in (target["first_name"], target["last_name"]) if part)
    flash(f"Declined {target_name or target['email']} ({target['email']}).", "success")
    return admin_section_redirect("pending-users")


@app.route("/admin/trainers/add", methods=["POST"])
@admin_required
def admin_add_trainer():
    id_number = request.form.get("id_number", "").strip()
    first_name = request.form.get("first_name", "").strip()
    last_name = request.form.get("last_name", "").strip()
    birthdate = request.form.get("birthdate", "").strip()
    phone_number = request.form.get("phone_number", "").strip()
    certification_names = parse_certification_names(request.form)

    if not all((id_number, first_name, last_name, birthdate, phone_number)):
        flash("Please complete all required trainer fields.", "error")
        return admin_section_redirect("trainers")
    if len(id_number) > 9:
        flash("Trainer ID number must be 9 characters or fewer.", "error")
        return admin_section_redirect("trainers")
    if any(len(value) > 50 for value in (first_name, last_name)):
        flash("Trainer first and last names must be 50 characters or fewer.", "error")
        return admin_section_redirect("trainers")
    if not is_valid_phone_number(phone_number):
        flash("Enter a valid trainer phone number (7 to 15 digits).", "error")
        return admin_section_redirect("trainers")
    try:
        parsed_birthdate = date.fromisoformat(birthdate)
    except ValueError:
        flash("Enter a valid trainer birthdate.", "error")
        return admin_section_redirect("trainers")
    if parsed_birthdate > date.today():
        flash("Trainer birthdate cannot be in the future.", "error")
        return admin_section_redirect("trainers")

    try:
        with closing(get_connection(app.config["DATABASE"])) as connection:
            connection.execute(
                """
                INSERT INTO Trainer (
                    trainer_id, first_name, last_name, birth_date, removal_date, phone_number
                ) VALUES (?, ?, ?, ?, NULL, ?)
                """,
                (id_number, first_name, last_name, birthdate, phone_number),
            )
            if certification_names:
                valid_names = {
                    row["workout_name"]
                    for row in connection.execute(
                        "SELECT workout_name FROM Special_Workout"
                    ).fetchall()
                }
                cert_rows = [
                    (id_number, workout_name)
                    for workout_name in sorted(certification_names)
                    if workout_name in valid_names
                ]
                if cert_rows:
                    connection.executemany(
                        """
                        INSERT INTO Trainer_Certification (
                            trainer_id, workout_name
                        ) VALUES (?, ?)
                        """,
                        cert_rows,
                    )
            connection.commit()
    except sqlite3.IntegrityError:
        flash("A trainer with that National ID already exists.", "error")
        return admin_section_redirect("trainers")

    flash(f"Added trainer {first_name} {last_name}.", "success")
    return admin_section_redirect("trainers")


@app.route("/admin/trainers/<trainer_id>/remove", methods=["POST"])
@admin_required
def admin_remove_trainer(trainer_id):
    today = date.today().isoformat()
    with closing(get_connection(app.config["DATABASE"])) as connection:
        trainer = connection.execute(
            "SELECT trainer_id, first_name, last_name, removal_date FROM Trainer WHERE trainer_id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None:
            flash("Trainer not found.", "error")
            return admin_section_redirect("trainers")
        if trainer["removal_date"] is not None:
            flash("This trainer has already been removed.", "error")
            return admin_section_redirect("trainers")

        connection.execute(
            "UPDATE Trainer SET removal_date = ? WHERE trainer_id = ?",
            (today, trainer_id),
        )
        connection.commit()

    trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
    flash(
        f"Removed {trainer_name} as of {format_display_date(today)}. "
        "Their history and existing scheduled workouts were preserved.",
        "success",
    )
    return admin_section_redirect("trainers")


@app.route("/admin/trainers/<trainer_id>/certifications", methods=["POST"])
@admin_required
def admin_update_trainer_certifications(trainer_id):
    new_cert_names = parse_certification_names(request.form)
    today = date.today().isoformat()

    with closing(get_connection(app.config["DATABASE"])) as connection:
        trainer = connection.execute(
            "SELECT trainer_id, first_name, last_name, removal_date FROM Trainer WHERE trainer_id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None:
            flash("Trainer not found.", "error")
            return admin_section_redirect("trainers")
        if trainer["removal_date"] is not None:
            flash("Cannot update certifications for a removed trainer.", "error")
            return admin_section_redirect("trainers")

        valid_trainings = {
            row["workout_name"]
            for row in connection.execute("SELECT workout_name FROM Special_Workout").fetchall()
        }
        new_cert_names &= valid_trainings

        current_cert_names = {
            row["workout_name"]
            for row in connection.execute(
                "SELECT workout_name FROM Trainer_Certification WHERE trainer_id = ?",
                (trainer_id,),
            ).fetchall()
        }
        removed_cert_names = current_cert_names - new_cert_names

        for training_name in sorted(removed_cert_names):
            conflict = connection.execute(
                """
                SELECT workout_date
                FROM Workout
                WHERE trainer_id = ? AND workout_name = ? AND workout_date >= ?
                ORDER BY workout_date ASC
                LIMIT 1
                """,
                (trainer_id, training_name, today),
            ).fetchone()
            if conflict is not None:
                trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
                flash(
                    f"Cannot remove '{training_name}' certification from {trainer_name} "
                    f"while assigned to an upcoming workout on "
                    f"{format_display_date(conflict['workout_date'])}. Replace the trainer first.",
                    "error",
                )
                return admin_section_redirect("trainers")

        connection.execute(
            "DELETE FROM Trainer_Certification WHERE trainer_id = ?",
            (trainer_id,),
        )
        if new_cert_names:
            connection.executemany(
                """
                INSERT INTO Trainer_Certification (trainer_id, workout_name)
                VALUES (?, ?)
                """,
                [(trainer_id, training_name) for training_name in sorted(new_cert_names)],
            )
        connection.commit()

    trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
    flash(f"Updated certifications for {trainer_name}.", "success")
    return admin_section_redirect("trainers")


@app.route("/admin/workouts/assign", methods=["POST"])
@admin_required
def admin_assign_workout():
    admin_user = get_current_user()
    workout_date = request.form.get("workout_date", "").strip()
    raw_slot_key = request.form.get("slot_key", "").strip()
    trainer_id = request.form.get("trainer_id", "").strip()
    raw_special_workout_name = request.form.get("special_workout_name", "").strip()

    if not workout_date or not raw_slot_key or not trainer_id:
        flash("Select a workout date, weekly slot, and active trainer.", "error")
        return admin_section_redirect("workout-assignments")

    try:
        parsed_date = date.fromisoformat(workout_date)
    except ValueError:
        flash("Enter a valid workout date.", "error")
        return admin_section_redirect("workout-assignments")
    if parsed_date < date.today():
        flash("Workouts can only be scheduled for today or a future date.", "error")
        return admin_section_redirect("workout-assignments")

    if "|" not in raw_slot_key:
        flash("Invalid slot selection.", "error")
        return admin_section_redirect("workout-assignments")
    slot_day_name, slot_start_time = raw_slot_key.split("|", 1)
    slot_key = parse_workout_key(workout_date, slot_start_time)
    if slot_key is None:
        flash("Invalid slot selection.", "error")
        return admin_section_redirect("workout-assignments")
    workout_date, slot_start_time = slot_key

    with closing(get_connection(app.config["DATABASE"])) as connection:
        slot = connection.execute(
            """
            SELECT day_of_week, start_time, workout_type
            FROM Fixed_Slot
            WHERE day_of_week = ? AND start_time = ?
            """,
            (slot_day_name, slot_start_time),
        ).fetchone()
        if slot is None:
            flash("Selected weekly slot was not found.", "error")
            return admin_section_redirect("workout-assignments")

        slot_day_index = DAY_NAME_TO_SUNDAY_INDEX.get(slot["day_of_week"])
        selected_weekday = get_sunday_based_weekday(parsed_date)
        slot_start_hhmmss = format_time_hhmmss(slot["start_time"])
        slot_start_hhmm = format_time_hhmm(slot_start_hhmmss)
        slot_end_hhmm = compute_end_time_hhmm(slot_start_hhmmss)
        if selected_weekday != slot_day_index:
            actual_day = parsed_date.strftime("%A")
            flash(
                f"{format_display_date(workout_date)} is a {actual_day}, which does not match "
                f"the {slot['day_of_week']} {slot_start_hhmm}–{slot_end_hhmm} slot.",
                "error",
            )
            return admin_section_redirect("workout-assignments")

        trainer = connection.execute(
            "SELECT trainer_id, first_name, last_name, removal_date FROM Trainer WHERE trainer_id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None or trainer["removal_date"] is not None:
            flash("Only active trainers can be assigned to new workouts.", "error")
            return admin_section_redirect("workout-assignments")

        workout_name = None
        if slot["workout_type"].lower() == "special":
            if not raw_special_workout_name:
                flash("Select a special training type for a special workout slot.", "error")
                return admin_section_redirect("workout-assignments")

            special_training = connection.execute(
                "SELECT workout_name FROM Special_Workout WHERE workout_name = ?",
                (raw_special_workout_name,),
            ).fetchone()
            if special_training is None:
                flash("Selected special training was not found in the catalog.", "error")
                return admin_section_redirect("workout-assignments")
            workout_name = special_training["workout_name"]

            certified_active_count = connection.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM Trainer_Certification tc
                JOIN Trainer t ON t.trainer_id = tc.trainer_id
                WHERE tc.workout_name = ? AND t.removal_date IS NULL
                """,
                (workout_name,),
            ).fetchone()["cnt"]
            if certified_active_count == 0:
                flash(
                    f"Cannot schedule '{workout_name}' because no active trainer is certified for it.",
                    "error",
                )
                return admin_section_redirect("workout-assignments")

            is_certified = connection.execute(
                """
                SELECT 1 AS found
                FROM Trainer_Certification
                WHERE trainer_id = ? AND workout_name = ?
                """,
                (trainer_id, workout_name),
            ).fetchone()
            if is_certified is None:
                trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
                flash(
                    f"{trainer_name} is not certified to lead '{workout_name}'.",
                    "error",
                )
                return admin_section_redirect("workout-assignments")

        try:
            connection.execute(
                """
                INSERT INTO Workout (
                    workout_date, day_of_week, start_time, workout_name, manager_id, trainer_id
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    workout_date,
                    slot["day_of_week"],
                    slot_start_hhmmss,
                    workout_name,
                    admin_user["id"],
                    trainer_id,
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError:
            flash(
                f"A workout is already scheduled for {slot['day_of_week']} "
                f"{format_display_date(workout_date)} at {slot_start_hhmm}.",
                "error",
            )
            return admin_section_redirect("workout-assignments")

    trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
    flash(
        f"Assigned {trainer_name} to {slot['day_of_week']} {format_display_date(workout_date)} "
        f"({slot_start_hhmm}–{slot_end_hhmm}).",
        "success",
    )
    return admin_section_redirect("workout-assignments")


@app.route("/admin/workouts/<workout_date>/<start_time>/replace-trainer", methods=["POST"])
@admin_required
def admin_replace_workout_trainer(workout_date, start_time):
    admin_user = get_current_user()
    new_trainer_id = request.form.get("trainer_id", "").strip()
    if not new_trainer_id:
        flash("Select an active trainer to replace the current assignment.", "error")
        return admin_section_redirect("workout-assignments")

    workout_key = parse_workout_key(workout_date, start_time)
    if workout_key is None:
        flash("Workout not found.", "error")
        return admin_section_redirect("workout-assignments")
    today = date.today().isoformat()
    with closing(get_connection(app.config["DATABASE"])) as connection:
        workout = connection.execute(
            """
            SELECT w.workout_date, w.start_time, w.workout_name, fs.workout_type
            FROM Workout w
            JOIN Fixed_Slot fs
                ON fs.day_of_week = w.day_of_week AND fs.start_time = w.start_time
            WHERE w.workout_date = ? AND w.start_time = ?
            """,
            workout_key,
        ).fetchone()
        if workout is None:
            flash("Workout not found.", "error")
            return admin_section_redirect("workout-assignments")
        if to_iso_date(workout["workout_date"]) < today:
            flash("Cannot replace the trainer on a past workout.", "error")
            return admin_section_redirect("workout-assignments")

        trainer = connection.execute(
            "SELECT trainer_id, first_name, last_name, removal_date FROM Trainer WHERE trainer_id = ?",
            (new_trainer_id,),
        ).fetchone()
        if trainer is None or trainer["removal_date"] is not None:
            flash("Select an active trainer.", "error")
            return admin_section_redirect("workout-assignments")

        if workout["workout_type"].lower() == "special" and workout["workout_name"]:
            is_certified = connection.execute(
                """
                SELECT 1 AS found
                FROM Trainer_Certification
                WHERE trainer_id = ? AND workout_name = ?
                """,
                (new_trainer_id, workout["workout_name"]),
            ).fetchone()
            if is_certified is None:
                trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
                flash(
                    f"{trainer_name} is not certified to lead '{workout['workout_name']}'.",
                    "error",
                )
                return admin_section_redirect("workout-assignments")

        connection.execute(
            """
            UPDATE Workout
            SET trainer_id = ?, manager_id = ?
            WHERE workout_date = ? AND start_time = ?
            """,
            (new_trainer_id, admin_user["id"], *workout_key),
        )
        connection.commit()

    trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
    flash(f"Replaced workout trainer with {trainer_name}.", "success")
    return admin_section_redirect("workout-assignments")


@app.route("/admin/special-trainings/add", methods=["POST"])
@admin_required
def admin_add_special_training():
    values, error = parse_special_training_form(request.form)
    if error:
        flash(error, "error")
        return admin_section_redirect("special-trainings")

    try:
        with closing(get_connection(app.config["DATABASE"])) as connection:
            connection.execute(
                """
                INSERT INTO Special_Workout (
                    workout_name, registration_price, difficulty_level, max_participants
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    values["name"],
                    values["price"],
                    values["difficulty"],
                    values["max_participants"],
                ),
            )
            connection.commit()
    except sqlite3.IntegrityError:
        flash(f"A special training named '{values['name']}' already exists in the catalog.", "error")
        return admin_section_redirect("special-trainings")

    flash(f"Added '{values['name']}' to the special trainings catalog.", "success")
    return admin_section_redirect("special-trainings")


@app.route("/admin/special-trainings/update", methods=["POST"])
@admin_required
def admin_update_special_training():
    original_name = request.form.get("original_name", "").strip()
    values, error = parse_special_training_form(request.form)
    if error:
        flash(error, "error")
        return admin_section_redirect("special-trainings")

    try:
        with closing(get_connection(app.config["DATABASE"])) as connection:
            existing = connection.execute(
                "SELECT workout_name FROM Special_Workout WHERE workout_name = ?",
                (original_name,),
            ).fetchone()
            if existing is None:
                flash("Special training not found.", "error")
                return admin_section_redirect("special-trainings")

            connection.execute(
                """
                UPDATE Special_Workout
                SET workout_name = ?, registration_price = ?, difficulty_level = ?, max_participants = ?
                WHERE workout_name = ?
                """,
                (
                    values["name"],
                    values["price"],
                    values["difficulty"],
                    values["max_participants"],
                    original_name,
                ),
            )
            connection.commit()
    except sqlite3.IntegrityError:
        flash(f"Another special training named '{values['name']}' already exists.", "error")
        return admin_section_redirect("special-trainings")

    flash(f"Updated '{values['name']}' in the special trainings catalog.", "success")
    return admin_section_redirect("special-trainings")


@app.route("/admin/membership-plans/<plan_name>/update", methods=["POST"])
@admin_required
def admin_update_membership_plan(plan_name):
    raw_price = request.form.get("price", "").strip()
    if not raw_price:
        flash("Please enter a membership price.", "error")
        return admin_section_redirect("membership-plans")

    try:
        price = float(raw_price)
    except ValueError:
        flash("Membership price must be a valid non-negative number.", "error")
        return admin_section_redirect("membership-plans")

    if not math.isfinite(price) or price < 0:
        flash("Membership price must be a valid non-negative number.", "error")
        return admin_section_redirect("membership-plans")

    if price > MAX_PRICE:
        flash("Membership price is too high.", "error")
        return admin_section_redirect("membership-plans")

    rounded_price = round(price, 2)
    with closing(get_connection(app.config["DATABASE"])) as connection:
        existing = connection.execute(
            "SELECT plan_name FROM Subscription_Plan WHERE plan_name = ?",
            (plan_name,),
        ).fetchone()
        if existing is None:
            flash("Membership plan not found.", "error")
            return admin_section_redirect("membership-plans")

        connection.execute(
            "UPDATE Subscription_Plan SET price = ? WHERE plan_name = ?",
            (rounded_price, plan_name),
        )
        connection.commit()

    flash(
        f"Updated {plan_name} membership price to {format_shekel_price(rounded_price)}.",
        "success",
    )
    return admin_section_redirect("membership-plans")


@app.route("/trainee/profile/health-declaration", methods=["POST"])
@login_required
def sign_health_declaration():
    user = get_current_user()
    if user["role"] != "trainee":
        return redirect(url_for("trainee_profile"))
    if user["health_declaration_signed"]:
        flash("Your health declaration is already signed.", "success")
        return redirect(url_for("trainee_profile"))

    if request.form.get("health_declaration_signed") != "1":
        flash("Please confirm and sign the health declaration toggle before saving.", "error")
        return redirect(url_for("trainee_profile"))

    with closing(get_connection(app.config["DATABASE"])) as connection:
        connection.execute(
            "UPDATE Trainee SET has_signed_health_declaration = 1 WHERE trainee_id = ?",
            (user["id"],),
        )
        connection.commit()

    flash("Your health declaration has been signed and saved.", "success")
    return redirect(url_for("trainee_profile"))


@app.route("/trainee/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    user = get_current_user()
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_password or not new_password or not confirm_password:
            flash("Please complete all password fields.", "error")
            return redirect(url_for("change_password"))
        if not verify_password(user["password"], current_password):
            flash("Your current password is incorrect.", "error")
            return redirect(url_for("change_password"))
        if len(new_password) < 8:
            flash("Your new password must be at least 8 characters.", "error")
            return redirect(url_for("change_password"))
        if new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
            return redirect(url_for("change_password"))
        if new_password == current_password:
            flash("Please choose a new password that differs from your current password.", "error")
            return redirect(url_for("change_password"))

        new_hash = generate_password_hash(new_password)
        with closing(get_connection(app.config["DATABASE"])) as connection:
            if user["role"] == "admin":
                connection.execute(
                    "UPDATE Manager SET password = ? WHERE manager_id = ?",
                    (new_hash, user["id"]),
                )
            else:
                connection.execute(
                    "UPDATE Trainee SET password = ? WHERE trainee_id = ?",
                    (new_hash, user["id"]),
                )
            connection.commit()

        flash("Your password has been updated.", "success")
        return redirect(url_for("trainee_profile"))

    return render_template("trainee/change_password.html")


@app.route("/trainee/purchase", methods=["GET", "POST"])
@login_required
def trainee_purchase():
    user = get_current_user()
    if not user["approved"]:
        flash(
            "Your account is awaiting admin approval. Membership purchases are unlocked once approved.",
            "error",
        )
        return redirect(url_for("trainee_profile"))

    today = date.today()
    today_iso = today.isoformat()

    if request.method == "POST":
        if user["role"] == "admin":
            flash("Administrator accounts already have full studio access.", "success")
            return redirect(url_for("trainee_purchase"))

        plan_name = request.form.get("plan_name", "").strip()
        with closing(get_connection(app.config["DATABASE"])) as connection:
            plan = connection.execute(
                "SELECT plan_name, duration_months, price FROM Subscription_Plan WHERE plan_name = ?",
                (plan_name,),
            ).fetchone()
            if plan is None:
                flash("Please choose a valid membership plan.", "error")
                return redirect(url_for("trainee_purchase"))

            already_today = connection.execute(
                "SELECT 1 AS found FROM Purchase WHERE trainee_id = ? AND purchase_date = ?",
                (user["id"], today_iso),
            ).fetchone()
            if already_today is not None:
                flash(
                    "You have already completed a membership purchase today. "
                    "Additional renewals can be made starting tomorrow.",
                    "error",
                )
                return redirect(url_for("trainee_purchase"))

            latest_active_end_raw = connection.execute(
                """
                SELECT MAX(end_date) AS max_end_date
                FROM Purchase
                WHERE trainee_id = ? AND end_date >= ?
                """,
                (user["id"], today_iso),
            ).fetchone()["max_end_date"]
            latest_active_end = to_iso_date(latest_active_end_raw)

            if latest_active_end:
                start_date = date.fromisoformat(latest_active_end) + timedelta(days=1)
            else:
                start_date = today

            end_date = add_months(start_date, int(plan["duration_months"])) - timedelta(days=1)
            amount_paid = round(float(plan["price"]), 2)

            try:
                connection.execute(
                    """
                    INSERT INTO Purchase (
                        trainee_id, plan_name, start_date, end_date, purchase_date, actual_amount_paid
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user["id"],
                        plan["plan_name"],
                        start_date.isoformat(),
                        end_date.isoformat(),
                        today_iso,
                        amount_paid,
                    ),
                )
                connection.commit()
            except sqlite3.IntegrityError:
                flash(
                    "You have already completed a membership purchase today. "
                    "Additional renewals can be made starting tomorrow.",
                    "error",
                )
                return redirect(url_for("trainee_purchase"))

        flash(
            f"Purchased {plan['plan_name']} membership for {format_shekel_price(amount_paid)} "
            f"(valid {format_display_date(start_date.isoformat())} – "
            f"{format_display_date(end_date.isoformat())}).",
            "success",
        )
        return redirect(url_for("trainee_purchase"))

    with closing(get_connection(app.config["DATABASE"])) as connection:
        membership = get_membership_summary(connection, user) if user["role"] == "trainee" else None
        plans = get_membership_plans_data(connection)
        latest_active_end = ""
        already_purchased_today = False
        recent_purchases = []
        if user["role"] == "trainee":
            latest_active_end_raw = connection.execute(
                """
                SELECT MAX(end_date) AS max_end_date
                FROM Purchase
                WHERE trainee_id = ? AND end_date >= ?
                """,
                (user["id"], today_iso),
            ).fetchone()["max_end_date"]
            latest_active_end = to_iso_date(latest_active_end_raw)
            already_purchased_today = (
                connection.execute(
                    "SELECT 1 AS found FROM Purchase WHERE trainee_id = ? AND purchase_date = ?",
                    (user["id"], today_iso),
                ).fetchone()
                is not None
            )
            recent_purchases = [
                {
                    "plan_name": row["plan_name"],
                    "start_date": format_display_date(row["start_date"]),
                    "end_date": format_display_date(row["end_date"]),
                    "purchase_date": format_display_date(row["purchase_date"]),
                    "amount_paid": format_shekel_price(row["actual_amount_paid"]),
                }
                for row in connection.execute(
                    """
                    SELECT plan_name, start_date, end_date, purchase_date, actual_amount_paid
                    FROM Purchase
                    WHERE trainee_id = ?
                    ORDER BY end_date DESC, purchase_date DESC
                    LIMIT 5
                    """,
                    (user["id"],),
                ).fetchall()
            ]
        next_start = (
            date.fromisoformat(latest_active_end) + timedelta(days=1)
            if latest_active_end
            else today
        )

    return render_template(
        "trainee/purchase.html",
        membership=membership,
        plans=plans,
        next_start_display=format_display_date(next_start.isoformat()),
        is_renewal=bool(latest_active_end),
        already_purchased_today=already_purchased_today,
        recent_purchases=recent_purchases,
        health_signed=bool(user["health_declaration_signed"]),
    )


DIFFICULTY_LABELS = {
    1: "Beginner",
    2: "Light",
    3: "Intermediate",
    4: "Advanced",
    5: "Expert",
}

WORKOUT_DESCRIPTION_PATTERNS = (
    (
        ("dressage",),
        "{name} refines rider posture, subtle aids, and graceful precision in partnership with the horse.",
    ),
    (
        ("jump", "hurdle", "obstacle", "fence"),
        "{name} builds confident takeoff timing, balanced approach lines, and clean fence technique.",
    ),
    (
        ("trail", "cross", "outdoor", "endurance"),
        "{name} develops steady stamina, calm pacing, and adaptable responsiveness across varied terrain.",
    ),
    (
        ("cavaletti", "pole", "grid"),
        "{name} sharpens stride rhythm, hindquarter engagement, and controlled footwork over ground poles.",
    ),
    (
        ("liberty", "ground", "lung", "in-hand"),
        "{name} nurtures quiet trust, clear body language, and attentive groundwork without tension.",
    ),
    (
        ("gallop", "canter", "trot", "pace", "speed"),
        "{name} elevates forward impulsion, fluid gait transitions, and composed rhythm at pace.",
    ),
    (
        ("pilates", "core", "posture", "seat"),
        "{name} strengthens deep core stability, centered alignment, and effortless balance in the saddle.",
    ),
    (
        ("yoga", "stretch", "flexib", "mobility", "recover"),
        "{name} restores supple mobility, calm breathwork, and gentle muscular release for lasting comfort.",
    ),
    (
        ("strength", "power", "condit", "crossfit", "hiit", "cardio"),
        "{name} builds athletic endurance, functional strength, and controlled power for peak studio form.",
    ),
    (
        ("balance", "agility", "coord", "precision"),
        "{name} hones fine coordination, symmetrical control, and poised movement through guided drills.",
    ),
    (
        ("box", "kick", "combat"),
        "{name} sharpens quick footwork, cardiovascular stamina, and disciplined focus under guided tempo.",
    ),
    (
        ("beginner", "intro", "basic", "foundat"),
        "{name} establishes relaxed confidence, safe fundamentals, and clear technique step by step.",
    ),
)


# See-through pictures shown sharp beside the card text, instead of a faded full-card drawing.
ADVANCED_JUMPING_CUTOUT_IMAGE = "images/2-fence-turned.webp"
CROSS_COUNTRY_CUTOUT_IMAGE = "images/cross-country-trakehner.webp"
CANTER_GALLOP_CUTOUT_IMAGE = "images/canter-gallop-anglo-arab.webp"
DRESSAGE_CUTOUT_IMAGE = "images/dressage-basics-lusitano.webp"
SEAT_BALANCE_CUTOUT_IMAGE = "images/seat-balance-appaloosa.webp"
SHOW_JUMPING_CUTOUT_IMAGE = "images/show-jumping-irish-sport-horse.webp"
TRAIL_RIDE_CUTOUT_IMAGE = "images/trail-ride-marwari.webp"
CUTOUT_WORKOUT_IMAGES = (
    ADVANCED_JUMPING_CUTOUT_IMAGE,
    CROSS_COUNTRY_CUTOUT_IMAGE,
    CANTER_GALLOP_CUTOUT_IMAGE,
    DRESSAGE_CUTOUT_IMAGE,
    SEAT_BALANCE_CUTOUT_IMAGE,
    SHOW_JUMPING_CUTOUT_IMAGE,
    TRAIL_RIDE_CUTOUT_IMAGE,
)

SPECIAL_WORKOUT_IMAGES = (
    (("advanced jump",), ADVANCED_JUMPING_CUTOUT_IMAGE),
    (("cross country", "cross-country"), CROSS_COUNTRY_CUTOUT_IMAGE),
    (("canter", "gallop"), CANTER_GALLOP_CUTOUT_IMAGE),
    (("advanced",), "images/workouts/cavaletti_polework.svg"),
    (("dressage",), DRESSAGE_CUTOUT_IMAGE),
    (("show jump",), SHOW_JUMPING_CUTOUT_IMAGE),
    (("jump", "hurdle", "obstacle", "fence"), "images/workouts/show_jumping_fundamentals.svg"),
    (("cross",), "images/workouts/equine_balance_mobility.svg"),
    (("trail",), TRAIL_RIDE_CUTOUT_IMAGE),
    (("endurance", "outdoor"), "images/workouts/trail_endurance.svg"),
    (("trot", "pace"), "images/workouts/liberty_groundwork.svg"),
    (("cavaletti", "pole", "grid"), "images/workouts/cavaletti_polework.svg"),
    (("liberty", "ground", "trust", "lung", "in-hand"), "images/workouts/liberty_groundwork.svg"),
    (("pilates", "core", "posture"), "images/workouts/core_seat_pilates.svg"),
    (("seat",), SEAT_BALANCE_CUTOUT_IMAGE),
    (("balance", "mobility", "stretch", "yoga", "flexib"), "images/workouts/equine_balance_mobility.svg"),
)

DEFAULT_SPECIAL_WORKOUT_IMAGE = "images/workouts/dressage_precision.svg"

# The same horses as on the workouts page, without the scenery, for the reports graph.
WORKOUT_HORSE_IMAGES = {
    ADVANCED_JUMPING_CUTOUT_IMAGE: "images/horses/advanced-jumping.webp",
    CROSS_COUNTRY_CUTOUT_IMAGE: "images/horses/cross-country.webp",
    CANTER_GALLOP_CUTOUT_IMAGE: "images/horses/canter-gallop.webp",
    DRESSAGE_CUTOUT_IMAGE: "images/horses/dressage-basics.webp",
    SEAT_BALANCE_CUTOUT_IMAGE: "images/horses/seat-balance.webp",
    SHOW_JUMPING_CUTOUT_IMAGE: "images/horses/show-jumping.webp",
    TRAIL_RIDE_CUTOUT_IMAGE: "images/horses/trail-ride.webp",
}


def get_special_workout_image_path(name):
    lowered = name.casefold()
    for keywords, static_path in SPECIAL_WORKOUT_IMAGES:
        if any(keyword in lowered for keyword in keywords):
            return static_path
    return DEFAULT_SPECIAL_WORKOUT_IMAGE


def get_special_workout_image(name):
    return url_for("static", filename=get_special_workout_image_path(name))


app.add_template_filter(format_display_date, "display_date")


@app.template_filter("workout_horse")
def get_workout_horse_image(name):
    """The horse of a workout; types without a horse of their own keep their workouts page picture."""
    static_path = get_special_workout_image_path(name)
    return url_for("static", filename=WORKOUT_HORSE_IMAGES.get(static_path, static_path))


def time_to_minutes(raw_time):
    if raw_time is None or raw_time == "":
        return -1
    if isinstance(raw_time, timedelta):
        return (int(raw_time.total_seconds()) // 60) % (24 * 60)
    if isinstance(raw_time, dt_time):
        return raw_time.hour * 60 + raw_time.minute
    try:
        parts = str(raw_time).split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except (ValueError, IndexError, AttributeError):
        return -1


def describe_workout_by_name(name, workout_type):
    if workout_type == "regular":
        return (
            "Regular Workout cultivates steady horse-and-rider harmony through "
            "balanced flatwork, rhythm, and guided conditioning."
        )
    lowered = name.casefold()
    for keywords, template in WORKOUT_DESCRIPTION_PATTERNS:
        if any(keyword in lowered for keyword in keywords):
            return template.format(name=name)
    return (
        f"{name} is a specialized FITTAU session focused on progressive technique, "
        "attentive coaching, and balanced conditioning."
    )


def parse_workout_start(workout_date, start_time):
    return datetime.fromisoformat(f"{to_iso_date(workout_date)} {format_time_hhmmss(start_time)}")


def get_week_start(workout_day):
    """The studio week runs Sunday to Saturday."""
    return workout_day - timedelta(days=get_sunday_based_weekday(workout_day))


def get_trainee_booking_state(connection, trainee_id):
    """Load a trainee's registrations and the quota counters derived from them.

    Quotas follow the workout's date (not the booking date) and count only active registrations.
    """
    state = {"statuses": {}, "cancelled_payments": {}, "regular_by_week": {}, "free_special_by_month": {}}
    for row in connection.execute(
        """
        SELECT r.workout_date, r.start_time, r.registration_status,
               r.actual_amount_paid, w.workout_name
        FROM Registration r
        JOIN Workout w ON w.workout_date = r.workout_date AND w.start_time = r.start_time
        WHERE r.trainee_id = ?
        """,
        (trainee_id,),
    ).fetchall():
        date_iso = to_iso_date(row["workout_date"])
        key = (date_iso, format_time_hhmmss(row["start_time"]))
        state["statuses"][key] = row["registration_status"]
        if row["registration_status"] != "active":
            state["cancelled_payments"][key] = float(row["actual_amount_paid"])
            continue
        if row["workout_name"] is None:
            week = get_week_start(date.fromisoformat(date_iso))
            state["regular_by_week"][week] = state["regular_by_week"].get(week, 0) + 1
        elif float(row["actual_amount_paid"]) == 0:
            month = date_iso[:7]
            state["free_special_by_month"][month] = state["free_special_by_month"].get(month, 0) + 1
    return state


def evaluate_booking(state, start_at, special_price, available_spots, now):
    """Apply the studio's registration rules to one workout.

    special_price is None for a regular workout. Returns the booking status, a short
    label, an explanation when booking is refused, and the amount the trainee must pay.
    A cancelled workout can be booked again under the same rules; a payment already made
    for it was not refunded, so it is not charged a second time.
    """
    def refused(status, label, message):
        return {"status": status, "label": label, "message": message, "amount": 0.0}

    key = (start_at.date().isoformat(), start_at.strftime("%H:%M:%S"))
    if state["statuses"].get(key) == "active":
        return refused("booked", "In your schedule", "This workout is already in your schedule.")
    if start_at <= now:
        return refused("started", "Already started", "This workout has already started.")
    if start_at > now + timedelta(days=REGISTRATION_WINDOW_DAYS):
        opens_on = format_display_date(start_at - timedelta(days=REGISTRATION_WINDOW_DAYS))
        return refused(
            "not_open",
            f"Opens {opens_on}",
            f"Registration opens {REGISTRATION_WINDOW_DAYS} days before the workout, on {opens_on}.",
        )
    if available_spots <= 0:
        return refused("full", "Fully booked", "This workout is fully booked.")

    amount = 0.0
    if special_price is None:
        week = get_week_start(start_at.date())
        if state["regular_by_week"].get(week, 0) >= WEEKLY_REGULAR_LIMIT:
            return refused(
                "week_limit",
                "Weekly limit reached",
                f"You already have {WEEKLY_REGULAR_LIMIT} regular workouts in that week (Sunday–Saturday).",
            )
    elif state["cancelled_payments"].get(key, 0) > 0:
        amount = 0.0
    elif state["free_special_by_month"].get(start_at.strftime("%Y-%m"), 0) >= MONTHLY_FREE_SPECIAL_LIMIT:
        amount = round(float(special_price), 2)
    return {"status": "open", "label": "", "message": "", "amount": amount}


def parse_workout_key(workout_date, start_time):
    """The date and start time that identify a workout, or None if they are not valid."""
    try:
        start_at = parse_workout_start(date.fromisoformat(workout_date), start_time)
    except ValueError:
        return None
    return start_at.date().isoformat(), start_at.strftime("%H:%M:%S")


def get_workout_for_booking(connection, workout_date, start_time):
    workout_key = parse_workout_key(workout_date, start_time)
    if workout_key is None:
        return None
    return connection.execute(
        """
        SELECT w.workout_date, w.day_of_week, w.start_time, w.workout_name,
               sw.registration_price, sw.max_participants,
               t.first_name AS trainer_first_name, t.last_name AS trainer_last_name,
               (
                   SELECT COUNT(*)
                   FROM Registration r
                   WHERE r.workout_date = w.workout_date
                     AND r.start_time = w.start_time
                     AND r.registration_status = 'active'
               ) AS active_registrations
        FROM Workout w
        JOIN Trainer t ON t.trainer_id = w.trainer_id
        LEFT JOIN Special_Workout sw ON sw.workout_name = w.workout_name
        WHERE w.workout_date = ? AND w.start_time = ?
        """,
        workout_key,
    ).fetchone()


def evaluate_workout_row(connection, trainee_id, workout, now):
    is_regular = workout["workout_name"] is None
    capacity = REGULAR_MAX_PARTICIPANTS if is_regular else int(workout["max_participants"])
    return evaluate_booking(
        get_trainee_booking_state(connection, trainee_id),
        parse_workout_start(workout["workout_date"], workout["start_time"]),
        None if is_regular else workout["registration_price"],
        capacity - int(workout["active_registrations"]),
        now,
    )


def get_workouts_page_data(connection, access_state, trainee_id=None):
    now = datetime.now()
    booking_state = get_trainee_booking_state(connection, trainee_id) if trainee_id else None
    today = date.today().isoformat()
    rows = connection.execute(
        """
        SELECT
            w.workout_date,
            w.day_of_week,
            w.start_time,
            w.workout_name,
            fs.workout_type,
            sw.difficulty_level AS special_training_difficulty,
            sw.max_participants AS special_training_max_participants,
            sw.registration_price AS special_training_price,
            t.first_name AS trainer_first_name,
            t.last_name AS trainer_last_name,
            COUNT(r.trainee_id) AS active_registrations
        FROM Workout w
        JOIN Fixed_Slot fs
            ON fs.day_of_week = w.day_of_week AND fs.start_time = w.start_time
        JOIN Trainer t ON t.trainer_id = w.trainer_id
        LEFT JOIN Special_Workout sw ON sw.workout_name = w.workout_name
        LEFT JOIN Registration r
            ON r.workout_date = w.workout_date
            AND r.start_time = w.start_time
            AND r.registration_status = 'active'
        WHERE w.workout_date >= ?
        GROUP BY
            w.workout_date,
            w.day_of_week,
            w.start_time,
            w.workout_name,
            fs.workout_type,
            sw.difficulty_level,
            sw.max_participants,
            sw.registration_price,
            t.first_name,
            t.last_name
        ORDER BY w.workout_date ASC, w.start_time ASC
        """,
        (today,),
    ).fetchall()

    grouped = {}
    used_html_keys = set()
    for row in rows:
        slot_type = row["workout_type"].lower()
        is_special = slot_type == "special" and bool(row["workout_name"])
        if is_special:
            type_name = row["workout_name"]
            group_key = f"special::{type_name}"
            category = "special"
            image_url = get_special_workout_image(type_name)
            difficulty = int(row["special_training_difficulty"])
            difficulty_label = DIFFICULTY_LABELS.get(difficulty, f"Level {difficulty}")
            difficulty_display = f"Level {difficulty} / 5 · {difficulty_label}"
            max_participants = int(row["special_training_max_participants"])
            price_display = f"₪{float(row['special_training_price']):,.2f} · 2 free/mo included"
        else:
            group_key = "regular"
            type_name = "Beginner Horseback Riding" if access_state == 1 else "Regular Workout"
            category = "regular"
            image_url = None
            difficulty = None
            difficulty_label = "All Levels"
            difficulty_display = "All Levels · Standard Pace"
            max_participants = REGULAR_MAX_PARTICIPANTS
            price_display = "Included in membership"

        if group_key not in grouped:
            base_slug = "regular" if category == "regular" else f"special-{slugify_identifier(type_name)}"
            html_key = base_slug
            suffix = 2
            while html_key in used_html_keys:
                html_key = f"{base_slug}-{suffix}"
                suffix += 1
            used_html_keys.add(html_key)

            base_group = {
                "key": html_key,
                "name": type_name,
                "workout_type": category,
                "image_url": image_url,
                "image_is_cutout": bool(image_url) and image_url.endswith(CUTOUT_WORKOUT_IMAGES),
                "dates": [],
                "_seen_dates": set(),
                "session_count": 0,
            }
            if access_state >= 2:
                base_group["description"] = describe_workout_by_name(type_name, category)
                base_group["sessions"] = []
            if access_state >= 3:
                base_group["difficulty"] = difficulty
                base_group["difficulty_label"] = difficulty_label
                base_group["difficulty_display"] = difficulty_display
                base_group["max_participants"] = max_participants
                base_group["price_display"] = price_display
            grouped[group_key] = base_group

        group = grouped[group_key]
        group["session_count"] += 1
        workout_date_iso = to_iso_date(row["workout_date"])
        formatted_date = format_display_date(row["workout_date"])
        if workout_date_iso not in group["_seen_dates"]:
            group["_seen_dates"].add(workout_date_iso)
            group["dates"].append({
                "iso": workout_date_iso,
                "display": formatted_date,
                "day_name": row["day_of_week"],
            })

        if access_state >= 2:
            trainer_name = f"{row['trainer_first_name']} {row['trainer_last_name']}".strip()
            start_hhmmss = format_time_hhmmss(row["start_time"])
            start_hhmm = format_time_hhmm(start_hhmmss)
            end_hhmm = compute_end_time_hhmm(start_hhmmss)
            session_item = {
                "id": f"{workout_date_iso}_{start_hhmmss}",
                "date_iso": workout_date_iso,
                "date_display": formatted_date,
                "day_name": row["day_of_week"],
                "start_time": start_hhmm,
                "end_time": end_hhmm,
                "start_minutes": time_to_minutes(start_hhmmss),
                "end_minutes": time_to_minutes(end_hhmm),
                "time_range": f"{start_hhmm}–{end_hhmm}",
                "trainer_name": trainer_name,
                "info_sentence": group["description"],
            }
            if access_state >= 3:
                active_registrations = int(row["active_registrations"] or 0)
                available_spots = max(0, max_participants - active_registrations)
                session_item["difficulty"] = difficulty
                session_item["difficulty_label"] = difficulty_label
                session_item["difficulty_display"] = difficulty_display
                session_item["max_participants"] = max_participants
                session_item["available_spots"] = available_spots
                session_item["is_full"] = available_spots == 0
                session_item["price_display"] = price_display
                if booking_state is not None:
                    booking = evaluate_booking(
                        booking_state,
                        parse_workout_start(workout_date_iso, start_hhmmss),
                        row["special_training_price"] if is_special else None,
                        available_spots,
                        now,
                    )
                    booking["start_time"] = start_hhmmss
                    booking["amount_display"] = format_shekel_price(booking["amount"])
                    session_item["booking"] = booking
            group["sessions"].append(session_item)

    workout_types = sorted(
        grouped.values(),
        key=lambda item: (0 if item["workout_type"] == "regular" else 1, item["name"].casefold()),
    )
    for item in workout_types:
        item.pop("_seen_dates", None)
        item["dates_iso_csv"] = ",".join(d["iso"] for d in item["dates"])
        if access_state >= 3:
            item["is_full"] = all(session_item["is_full"] for session_item in item["sessions"])
            item["difficulty_filter_key"] = (
                str(item["difficulty"]) if item.get("difficulty") is not None else "regular"
            )

    return workout_types


@app.route("/workouts")
def workouts():
    user = get_current_user()
    membership = None

    with closing(get_connection(app.config["DATABASE"])) as connection:
        if user is None:
            access_state = 1
        elif user["role"] == "admin":
            access_state = 3
        else:
            membership = get_membership_summary(connection, user)
            access_state = 3 if membership["effective_status"] == "Active" else 2

        # Only trainees with an active membership can add workouts to a schedule.
        trainee_id = user["id"] if membership and access_state == 3 else None
        workout_types = get_workouts_page_data(connection, access_state, trainee_id)

    all_date_isos = sorted({
        dt["iso"]
        for wtype in workout_types
        for dt in wtype["dates"]
    })
    workout_date_min = all_date_isos[0] if all_date_isos else date.today().isoformat()
    workout_date_max = all_date_isos[-1] if all_date_isos else ""

    return render_template(
        "workouts.html",
        access_state=access_state,
        workout_types=workout_types,
        membership=membership,
        workout_date_min=workout_date_min,
        workout_date_max=workout_date_max,
    )


def member_required(view):
    """Allow only trainees whose membership is active right now."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if user is None:
            return redirect(url_for("login"))
        if user["role"] == "admin":
            return redirect(url_for("trainee_profile", section="workout-assignments"))
        with closing(get_connection(app.config["DATABASE"])) as connection:
            membership = get_membership_summary(connection, user)
        if membership["effective_status"] != "Active":
            flash(f"An active membership is required to use your schedule. {membership['status_note']}", "error")
            can_purchase = user["approved"] and user["health_declaration_signed"]
            return redirect(url_for("trainee_purchase" if can_purchase else "trainee_profile"))
        return view(*args, **kwargs)

    return wrapped_view


def build_week_calendar(connection, booked_items, regular_by_week, requested_week, now):
    """Lay out one Sunday-Saturday week of active bookings for the calendar view."""
    current_week = get_week_start(now.date())
    booked_weeks = [get_week_start(item["start_at"].date()) for item in booked_items]
    first_week = min([current_week, *booked_weeks])
    window_end = (now + timedelta(days=REGISTRATION_WINDOW_DAYS)).date()
    last_week = max([get_week_start(window_end), *booked_weeks])
    try:
        week_start = get_week_start(date.fromisoformat(requested_week))
    except (ValueError, OverflowError):
        week_start = current_week
    week_start = min(max(week_start, first_week), last_week)

    # The visible hours come from the studio's fixed weekly slots.
    slot_minutes = [
        time_to_minutes(row["start_time"])
        for row in connection.execute("SELECT DISTINCT start_time FROM Fixed_Slot").fetchall()
    ] or [8 * 60]
    first_hour = min(slot_minutes) // 60
    last_hour = math.ceil((max(slot_minutes) + WORKOUT_DURATION_MINUTES) / 60)

    days = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        entries = [
            {**item, "offset_hours": time_to_minutes(item["start_time"]) / 60 - first_hour}
            for item in booked_items
            if item["start_at"].date() == day
        ]
        days.append({
            "name": day.strftime("%A"),
            "date_display": day.strftime("%b %d"),
            "is_today": day == now.date(),
            "entries": entries,
        })

    next_item = next((item for item in booked_items if item["start_at"] > now), None)
    return {
        "label": f"{format_display_date(week_start)} – {format_display_date(week_start + timedelta(days=6))}",
        "days": days,
        "hours": [f"{hour:02d}:00" for hour in range(first_hour, last_hour)],
        "duration_hours": WORKOUT_DURATION_MINUTES / 60,
        "regular_count": regular_by_week.get(week_start, 0),
        "is_empty": not any(day["entries"] for day in days),
        "is_current": week_start == current_week,
        "previous_week": (week_start - timedelta(days=7)).isoformat() if week_start > first_week else None,
        "next_week": (week_start + timedelta(days=7)).isoformat() if week_start < last_week else None,
        "next_booking": next_item,
    }


def get_schedule_page_data(connection, trainee_id, now, requested_week=""):
    """Split a trainee's registrations into a calendar week, upcoming weeks and history."""
    rows = connection.execute(
        """
        SELECT r.workout_date, r.start_time, r.registration_status, r.actual_amount_paid,
               w.day_of_week, w.workout_name, sw.difficulty_level,
               t.first_name AS trainer_first_name, t.last_name AS trainer_last_name
        FROM Registration r
        JOIN Workout w ON w.workout_date = r.workout_date AND w.start_time = r.start_time
        JOIN Trainer t ON t.trainer_id = w.trainer_id
        LEFT JOIN Special_Workout sw ON sw.workout_name = w.workout_name
        WHERE r.trainee_id = ?
        ORDER BY r.workout_date ASC, r.start_time ASC
        """,
        (trainee_id,),
    ).fetchall()
    state = get_trainee_booking_state(connection, trainee_id)

    weeks = {}
    history = []
    booked_items = []
    for row in rows:
        start_at = parse_workout_start(row["workout_date"], row["start_time"])
        is_special = row["workout_name"] is not None
        is_cancelled = row["registration_status"] == "cancelled"
        amount = float(row["actual_amount_paid"])
        if amount > 0:
            payment_display = f"{format_shekel_price(amount)} paid"
        elif is_special:
            payment_display = "Free monthly special"
        else:
            payment_display = "Included in membership"
        item = {
            "name": row["workout_name"] or "Regular Workout",
            "is_special": is_special,
            "start_at": start_at,
            "is_upcoming": not is_cancelled and start_at > now,
            "date_iso": start_at.date().isoformat(),
            "date_display": f"{row['day_of_week']}, {format_display_date(start_at)}",
            "start_time": format_time_hhmmss(row["start_time"]),
            "time_range": f"{format_time_hhmm(row['start_time'])}–{compute_end_time_hhmm(row['start_time'])}",
            "trainer_name": f"{row['trainer_first_name']} {row['trainer_last_name']}".strip(),
            "difficulty_display": f"Level {row['difficulty_level']} / 5" if is_special else "All levels",
            "payment_display": payment_display,
            "is_paid": amount > 0,
            "status_label": "Cancelled" if is_cancelled else "Completed",
        }
        if not is_cancelled:
            booked_items.append(item)
        elif start_at > now:
            # A cancelled workout that has not started yet can be added back from the history.
            workout = get_workout_for_booking(connection, row["workout_date"], row["start_time"])
            item["rebooking"] = evaluate_workout_row(connection, trainee_id, workout, now)
            item["rebooking"]["amount_display"] = format_shekel_price(item["rebooking"]["amount"])
        if not item["is_upcoming"]:
            history.append(item)
            continue
        week_start = get_week_start(start_at.date())
        week = weeks.setdefault(week_start, {
            "label": (
                f"{format_display_date(week_start)} – "
                f"{format_display_date(week_start + timedelta(days=6))}"
            ),
            "regular_count": state["regular_by_week"].get(week_start, 0),
            "entries": [],
        })
        week["entries"].append(item)

    # The registration window can reach into the next calendar month.
    months = sorted({
        moment.strftime("%Y-%m"): moment.strftime("%B")
        for moment in (now, now + timedelta(days=REGISTRATION_WINDOW_DAYS))
    }.items())
    free_specials = [
        {
            "month": month_name,
            "remaining": max(
                0, MONTHLY_FREE_SPECIAL_LIMIT - state["free_special_by_month"].get(month_key, 0)
            ),
        }
        for month_key, month_name in months
    ]
    return {
        "calendar": build_week_calendar(
            connection, booked_items, state["regular_by_week"], requested_week, now
        ),
        "weeks": list(weeks.values()),
        "upcoming_count": sum(len(week["entries"]) for week in weeks.values()),
        "cancellable": [item for item in booked_items if item["is_upcoming"]],
        "history": {
            "completed": [item for item in reversed(history) if item["status_label"] == "Completed"],
            "cancelled": [item for item in reversed(history) if item["status_label"] == "Cancelled"],
        },
        "free_specials": free_specials,
    }


@app.route("/trainee/schedule")
@member_required
def trainee_schedule():
    user = get_current_user()
    now = datetime.now()
    pending_payment = None
    # Calendar is the default; a switch to the list is remembered until logout.
    if request.args.get("view") in ("calendar", "list"):
        session["schedule_view"] = request.args["view"]
    with closing(get_connection(app.config["DATABASE"])) as connection:
        # A paid special workout lands here first so the trainee can approve its price.
        if request.args.get("pay_date"):
            workout = get_workout_for_booking(
                connection, request.args["pay_date"], request.args.get("pay_time", "")
            )
            if workout is not None:
                booking = evaluate_workout_row(connection, user["id"], workout, now)
                if booking["status"] == "open" and booking["amount"] > 0:
                    pending_payment = {
                        "name": workout["workout_name"],
                        "date_iso": to_iso_date(workout["workout_date"]),
                        "date_display": f"{workout['day_of_week']}, {format_display_date(workout['workout_date'])}",
                        "start_time": format_time_hhmmss(workout["start_time"]),
                        "time_range": (
                            f"{format_time_hhmm(workout['start_time'])}–"
                            f"{compute_end_time_hhmm(workout['start_time'])}"
                        ),
                        "trainer_name": f"{workout['trainer_first_name']} {workout['trainer_last_name']}".strip(),
                        "amount": f"{booking['amount']:.2f}",
                        "amount_display": format_shekel_price(booking["amount"]),
                    }
        schedule = get_schedule_page_data(
            connection, user["id"], now, request.args.get("week", "")
        )

    return render_template(
        "trainee/schedule.html",
        schedule=schedule,
        pending_payment=pending_payment,
        schedule_view=session.get("schedule_view", "calendar"),
        weekly_limit=WEEKLY_REGULAR_LIMIT,
        free_special_limit=MONTHLY_FREE_SPECIAL_LIMIT,
    )


@app.route("/trainee/schedule/add", methods=["POST"])
@member_required
def add_to_schedule():
    user = get_current_user()
    workout_date = request.form.get("workout_date", "").strip()
    start_time = request.form.get("start_time", "").strip()
    approved_amount = request.form.get("approved_amount", "").strip()
    now = datetime.now()

    with closing(get_connection(app.config["DATABASE"])) as connection:
        # Lock before checking so two people cannot take the last spot together.
        workout_key = parse_workout_key(workout_date, start_time)
        workout = None
        if workout_key is not None:
            lock_for_booking(connection, user["id"], *workout_key)
            workout = get_workout_for_booking(connection, *workout_key)
        if workout is None:
            flash("That workout was not found.", "error")
            return redirect(url_for("workouts"))

        booking = evaluate_workout_row(connection, user["id"], workout, now)
        if booking["status"] != "open":
            flash(booking["message"], "error")
            return redirect(url_for("workouts"))

        # The approved amount must match the current price, in case it changed meanwhile.
        if booking["amount"] > 0 and approved_amount != f"{booking['amount']:.2f}":
            if approved_amount:
                flash("The price of this workout has changed. Please review it again.", "error")
            return redirect(url_for(
                "trainee_schedule",
                pay_date=to_iso_date(workout["workout_date"]),
                pay_time=format_time_hhmmss(workout["start_time"]),
            ))

        # Booking a cancelled workout again reuses its row and keeps what was already paid.
        booked_at = now.strftime("%Y-%m-%d %H:%M:%S")
        rebooked = connection.execute(
            """
            UPDATE Registration
            SET registration_datetime = ?, registration_status = 'active',
                cancellation_datetime = NULL, actual_amount_paid = actual_amount_paid + ?
            WHERE trainee_id = ? AND workout_date = ? AND start_time = ?
            """,
            (booked_at, booking["amount"], user["id"], *workout_key),
        ).rowcount
        if not rebooked:
            connection.execute(
                """
                INSERT INTO Registration (
                    trainee_id, workout_date, start_time, registration_datetime,
                    registration_status, actual_amount_paid
                ) VALUES (?, ?, ?, ?, 'active', ?)
                """,
                (user["id"], *workout_key, booked_at, booking["amount"]),
            )
        connection.commit()

    flash(
        f"{workout['workout_name'] or 'Regular Workout'} on {format_display_date(workout['workout_date'])} "
        f"at {format_time_hhmm(workout['start_time'])} was added to your schedule.",
        "success",
    )
    return redirect(url_for("trainee_schedule", week=to_iso_date(workout["workout_date"])))


@app.route("/trainee/schedule/cancel", methods=["POST"])
@member_required
def cancel_scheduled_workout():
    user = get_current_user()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    workout_date = request.form.get("workout_date", "").strip()
    workout_key = parse_workout_key(workout_date, request.form.get("start_time", "").strip())
    if workout_key is None:
        flash("Only upcoming workouts in your schedule can be cancelled.", "error")
        return redirect(url_for("trainee_schedule"))
    # Cancelling keeps the row and the amount paid, because reports need both.
    with closing(get_connection(app.config["DATABASE"])) as connection:
        cancelled = connection.execute(
            """
            UPDATE Registration
            SET registration_status = 'cancelled', cancellation_datetime = ?
            WHERE trainee_id = ? AND workout_date = ? AND start_time = ?
              AND registration_status = 'active'
              AND workout_date || ' ' || start_time > ?
            """,
            (
                now,
                user["id"],
                *workout_key,
                now,
            ),
        ).rowcount
        connection.commit()

    if cancelled:
        flash("The workout was removed from your schedule.", "success")
    else:
        flash("Only upcoming workouts in your schedule can be cancelled.", "error")
    return redirect(url_for("trainee_schedule", week=workout_date))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run()
