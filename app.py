import calendar
import math
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    ensure_admin_users,
    get_connection,
    initialize_database,
    seed_sample_workouts_data,
)


DEFAULT_ADMIN_EMAILS = ("ryanshowgan2003@gmail.com",)


def load_admin_emails():
    raw_value = os.environ.get("FITTAU_ADMIN_EMAILS")
    if raw_value is None:
        return {email.casefold() for email in DEFAULT_ADMIN_EMAILS}
    return {
        email.strip().casefold()
        for email in raw_value.split(",")
        if email.strip()
    }


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get(
    "FITTAU_DATABASE",
    str(Path(app.instance_path) / "fittau.sqlite"),
)
app.config["ADMIN_EMAILS"] = load_admin_emails()
initialize_database(app.config["DATABASE"])
ensure_admin_users(app.config["DATABASE"], app.config["ADMIN_EMAILS"])
if os.environ.get("FITTAU_SKIP_SEED") != "1":
    seed_sample_workouts_data(app.config["DATABASE"])


def get_current_user():
    if "current_user" not in g:
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
        else:
            with closing(get_connection(app.config["DATABASE"])) as connection:
                user = connection.execute(
                    """
                    SELECT
                        id, id_number, email, password_hash, phone_number,
                        birthdate, first_name, last_name, registration_date,
                        city, street, house_number, health_declaration_signed,
                        approved, role
                    FROM users
                    WHERE id = ?
                    """,
                    (user_id,),
                ).fetchone()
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
    try:
        return date.fromisoformat(raw_value).strftime("%b %d, %Y")
    except ValueError:
        return raw_value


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
        FROM membership_plans
        ORDER BY duration_months ASC, plan_name COLLATE NOCASE ASC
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
    if not phone_number or len(phone_number) > 32:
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
        return None, "Price must be a valid non-negative number."
    if not math.isfinite(price) or price < 0:
        return None, "Price must be a valid non-negative number."

    return {
        "name": name,
        "difficulty": difficulty,
        "max_participants": max_participants,
        "price": round(price, 2),
    }, None


def parse_certification_ids(form):
    certification_ids = set()
    for raw_id in form.getlist("certification_ids"):
        try:
            certification_ids.add(int(raw_id))
        except ValueError:
            continue
    return certification_ids


def get_admin_dashboard_data(connection):
    today = date.today().isoformat()

    pending_rows = connection.execute(
        """
        SELECT
            id, id_number, email, phone_number, birthdate,
            first_name, last_name, registration_date, city,
            street, house_number, health_declaration_signed
        FROM users
        WHERE role = 'trainee' AND approved = 0
        ORDER BY registration_date ASC, id ASC
        """
    ).fetchall()

    pending_users = []
    for row in pending_rows:
        full_name = " ".join(part for part in (row["first_name"], row["last_name"]) if part)
        street_line = " ".join(part for part in (row["street"], row["house_number"]) if part)
        address = ", ".join(part for part in (street_line, row["city"]) if part)
        pending_users.append({
            "id": row["id"],
            "full_name": full_name or "Not provided",
            "id_number": row["id_number"] or "Not provided",
            "email": row["email"],
            "phone_number": row["phone_number"] or "Not provided",
            "birthdate": format_display_date(row["birthdate"]) or "Not provided",
            "address": address or "Not provided",
            "registration_date": format_display_date(row["registration_date"]) or "Not recorded",
            "health_declaration_signed": bool(row["health_declaration_signed"]),
        })

    approved_trainee_count = connection.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'trainee' AND approved = 1"
    ).fetchone()[0]

    training_rows = connection.execute(
        """
        SELECT
            st.id,
            st.name,
            st.price,
            st.difficulty,
            st.max_participants,
            COUNT(t.id) AS certified_active_count
        FROM special_trainings st
        LEFT JOIN trainer_certifications tc ON tc.special_training_id = st.id
        LEFT JOIN trainers t ON t.id = tc.trainer_id AND t.removal_date IS NULL
        GROUP BY st.id
        ORDER BY st.name COLLATE NOCASE ASC
        """
    ).fetchall()
    special_trainings = [
        {
            "id": row["id"],
            "name": row["name"],
            "price": row["price"],
            "price_input": f"{row['price']:.2f}",
            "price_display": f"₪{row['price']:,.2f}",
            "difficulty": row["difficulty"],
            "max_participants": row["max_participants"],
            "certified_active_count": row["certified_active_count"],
        }
        for row in training_rows
    ]

    cert_rows = connection.execute(
        """
        SELECT tc.trainer_id, st.id AS special_training_id, st.name AS training_name
        FROM trainer_certifications tc
        JOIN special_trainings st ON st.id = tc.special_training_id
        ORDER BY st.name COLLATE NOCASE ASC
        """
    ).fetchall()
    trainer_certs = {}
    for row in cert_rows:
        trainer_certs.setdefault(row["trainer_id"], []).append({
            "id": row["special_training_id"],
            "name": row["training_name"],
        })

    upcoming_count_rows = connection.execute(
        """
        SELECT trainer_id, COUNT(*) AS cnt
        FROM workouts
        WHERE workout_date >= ?
        GROUP BY trainer_id
        """,
        (today,),
    ).fetchall()
    upcoming_counts = {row["trainer_id"]: row["cnt"] for row in upcoming_count_rows}

    trainer_rows = connection.execute(
        """
        SELECT id, id_number, first_name, last_name, birthdate, phone_number, removal_date
        FROM trainers
        ORDER BY removal_date IS NOT NULL ASC, first_name COLLATE NOCASE ASC, last_name COLLATE NOCASE ASC
        """
    ).fetchall()

    active_trainers = []
    removed_trainers = []
    for row in trainer_rows:
        certs = trainer_certs.get(row["id"], [])
        cert_ids = {cert["id"] for cert in certs}
        trainer_info = {
            "id": row["id"],
            "id_number": row["id_number"],
            "full_name": f"{row['first_name']} {row['last_name']}".strip(),
            "birthdate": format_display_date(row["birthdate"]) or row["birthdate"],
            "phone_number": row["phone_number"],
            "removal_date": format_display_date(row["removal_date"]) if row["removal_date"] else None,
            "certifications": certs,
            "certification_ids": cert_ids,
            "certification_ids_csv": ",".join(str(cid) for cid in sorted(cert_ids)),
            "upcoming_workouts_count": upcoming_counts.get(row["id"], 0),
        }
        if row["removal_date"] is None:
            active_trainers.append(trainer_info)
        else:
            removed_trainers.append(trainer_info)

    weekly_slots = [
        dict(row)
        for row in connection.execute(
            """
            SELECT id, day_of_week, day_name, start_time, end_time, workout_type
            FROM weekly_slots
            ORDER BY day_of_week ASC, start_time ASC
            """
        ).fetchall()
    ]

    workout_rows = connection.execute(
        """
        SELECT
            w.id,
            w.workout_date,
            w.special_training_id,
            w.trainer_id,
            ws.day_name,
            ws.start_time,
            ws.end_time,
            ws.workout_type,
            st.name AS special_training_name,
            st.difficulty AS special_training_difficulty,
            t.first_name AS trainer_first_name,
            t.last_name AS trainer_last_name,
            t.removal_date AS trainer_removal_date,
            u.first_name AS admin_first_name,
            u.last_name AS admin_last_name
        FROM workouts w
        JOIN weekly_slots ws ON ws.id = w.slot_id
        JOIN trainers t ON t.id = w.trainer_id
        JOIN users u ON u.id = w.admin_user_id
        LEFT JOIN special_trainings st ON st.id = w.special_training_id
        WHERE w.workout_date >= ?
        ORDER BY w.workout_date ASC, ws.start_time ASC
        """,
        (today,),
    ).fetchall()

    upcoming_workouts = []
    for row in workout_rows:
        if row["workout_type"] == "special" and row["special_training_id"] is not None:
            eligible_trainers = [
                trainer
                for trainer in active_trainers
                if row["special_training_id"] in trainer["certification_ids"]
            ]
        else:
            eligible_trainers = active_trainers

        upcoming_workouts.append({
            "id": row["id"],
            "workout_date": format_display_date(row["workout_date"]),
            "day_name": row["day_name"],
            "time_range": f"{row['start_time']}–{row['end_time']}",
            "workout_type": row["workout_type"],
            "special_training_name": row["special_training_name"],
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
        SELECT id, plan_name, start_date, end_date, purchase_date, amount_paid
        FROM purchases
        WHERE user_id = ? AND start_date <= ? AND end_date >= ?
        ORDER BY end_date DESC, id DESC
        LIMIT 1
        """,
        (user["id"], today, today),
    ).fetchone()

    latest_purchase = current_purchase
    if latest_purchase is None:
        latest_purchase = connection.execute(
            """
            SELECT id, plan_name, start_date, end_date, purchase_date, amount_paid
            FROM purchases
            WHERE user_id = ?
            ORDER BY end_date DESC, purchase_date DESC, id DESC
            LIMIT 1
            """,
            (user["id"],),
        ).fetchone()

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
    elif latest_purchase is not None and latest_purchase["end_date"] < today:
        effective_status = "Expired"
        status_variant = "expired"
        status_note = "Your latest membership period has ended."
    elif latest_purchase is not None and latest_purchase["start_date"] > today:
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
            "amount_paid": f"₪{latest_purchase['amount_paid']:,.2f}",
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
            "nav": ("home", "workouts", "profile", "purchase"),
            "actions": ("logout",),
            "active": "home",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_trainers", "admin_console"),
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
            "nav": ("home", "workouts", "profile", "purchase"),
            "actions": ("logout",),
            "active": "workouts",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_trainers", "admin_console"),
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
            "nav": ("home", "workouts", "profile", "purchase"),
            "actions": ("logout",),
            "active": "profile",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_approvals", "admin_trainers", "admin_schedule", "admin_catalog", "admin_pricing"),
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
            "nav": ("home", "admin_console", "change_password"),
            "actions": ("logout",),
            "active": "change_password",
        },
    },
    "purchase": {
        "trainee_approved": {
            "nav": ("home", "workouts", "profile", "purchase"),
            "actions": ("logout",),
            "active": "purchase",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_console", "purchase"),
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
            "nav": ("home", "workouts", "profile", "purchase"),
            "actions": ("logout",),
            "active": None,
        },
        "admin": {
            "nav": ("home", "workouts", "admin_console"),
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
            "nav": ("home", "workouts", "profile", "purchase"),
            "actions": ("logout",),
            "active": "workouts",
        },
        "admin": {
            "nav": ("home", "workouts", "admin_schedule", "admin_console"),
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
            "nav": ("home", "admin_console", "admin_trainers", "admin_schedule", "admin_catalog"),
            "actions": ("logout",),
            "active": "admin_console",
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
        "profile": {
            "id": "profile",
            "label": "My Profile",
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
        "admin_console": {
            "id": "admin_console",
            "label": "Admin Console",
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
        "login": {
            "id": "login",
            "label": "Log in",
            "href": url_for("login"),
            "icon": None,
            "variant": "secondary",
            "method": "get",
            "allowed_roles": {"guest"},
        },
        "register": {
            "id": "register",
            "label": "Get Started",
            "href": url_for("register"),
            "icon": None,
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
        "show_role_badge": user_role == "admin",
        "role_label": "Admin" if user_role == "admin" else None,
    }


@app.context_processor
def inject_template_context():
    user = get_current_user()
    return {
        "current_user": user,
        "is_admin": bool(user and user["role"] == "admin"),
        "get_page_navigation": get_page_navigation,
    }


@app.route("/")
def home():
    return render_template("base.html")


@app.route("/login.html", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and get_current_user() is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().casefold()
        password = request.form.get("password", "")

        if not email or not password:
            return redirect(url_for("login", error="missing_fields"))

        with closing(get_connection(app.config["DATABASE"])) as connection:
            user = connection.execute(
                "SELECT id, password_hash, role FROM users WHERE email = ?",
                (email,),
            ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            return redirect(url_for("login", error="invalid_credentials"))

        session.clear()
        session["user_id"] = user["id"]
        session["user_role"] = user["role"]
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
            return redirect(url_for("register", notice="required_fields"))
        if len(id_number) > 32:
            return redirect(url_for("register", notice="invalid_id"))
        if not email or "@" not in email or any(character.isspace() for character in email):
            return redirect(url_for("register", notice="invalid_email"))
        if len(password) < 8:
            return redirect(url_for("register", notice="password_too_short"))
        if not is_valid_phone_number(phone_number):
            return redirect(url_for("register", notice="invalid_phone"))
        if any(len(value) > 100 for value in (first_name, last_name, city, street)):
            return redirect(url_for("register", notice="field_too_long"))
        if len(house_number) > 32:
            return redirect(url_for("register", notice="field_too_long"))
        try:
            parsed_birthdate = date.fromisoformat(birthdate)
        except ValueError:
            return redirect(url_for("register", notice="invalid_birthdate"))
        if parsed_birthdate > date.today():
            return redirect(url_for("register", notice="invalid_birthdate"))

        is_configured_admin = email in app.config["ADMIN_EMAILS"]
        user_role = "admin" if is_configured_admin else "trainee"
        approved = 1 if is_configured_admin else 0

        try:
            with closing(get_connection(app.config["DATABASE"])) as connection:
                connection.execute(
                    """
                    INSERT INTO users (
                        id_number, email, password_hash, phone_number,
                        birthdate, first_name, last_name, registration_date,
                        city, street, house_number, health_declaration_signed,
                        approved, role
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        id_number,
                        email,
                        generate_password_hash(password),
                        phone_number,
                        birthdate,
                        first_name,
                        last_name,
                        date.today().isoformat(),
                        city,
                        street,
                        house_number,
                        health_declaration_signed,
                        approved,
                        user_role,
                    ),
                )
                connection.commit()
        except sqlite3.IntegrityError:
            return redirect(url_for("register", notice="account_exists"))
        return redirect(url_for("register", notice="account_created"))

    return render_template("register.html")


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
        "birthdate": format_display_date(user["birthdate"]) or "Not provided",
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


@app.route("/admin/users/<int:user_id>/approve", methods=["POST"])
@admin_required
def admin_approve_user(user_id):
    with closing(get_connection(app.config["DATABASE"])) as connection:
        target = connection.execute(
            """
            SELECT id, first_name, last_name, email, approved
            FROM users
            WHERE id = ? AND role = 'trainee'
            """,
            (user_id,),
        ).fetchone()
        if target is None:
            flash("Trainee account not found.", "error")
            return admin_section_redirect("pending-users")
        if target["approved"]:
            flash(f"{target['email']} is already approved.", "success")
            return admin_section_redirect("pending-users")

        connection.execute(
            "UPDATE users SET approved = 1 WHERE id = ?",
            (user_id,),
        )
        connection.commit()

    target_name = " ".join(part for part in (target["first_name"], target["last_name"]) if part)
    flash(f"Approved {target_name or target['email']} ({target['email']}).", "success")
    return admin_section_redirect("pending-users")


@app.route("/admin/trainers/add", methods=["POST"])
@admin_required
def admin_add_trainer():
    id_number = request.form.get("id_number", "").strip()
    first_name = request.form.get("first_name", "").strip()
    last_name = request.form.get("last_name", "").strip()
    birthdate = request.form.get("birthdate", "").strip()
    phone_number = request.form.get("phone_number", "").strip()
    certification_ids = parse_certification_ids(request.form)

    if not all((id_number, first_name, last_name, birthdate, phone_number)):
        flash("Please complete all required trainer fields.", "error")
        return admin_section_redirect("trainers")
    if len(id_number) > 32:
        flash("Trainer ID number must be 32 characters or fewer.", "error")
        return admin_section_redirect("trainers")
    if any(len(value) > 100 for value in (first_name, last_name)):
        flash("Trainer first and last names must be 100 characters or fewer.", "error")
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
            cursor = connection.execute(
                """
                INSERT INTO trainers (
                    id_number, first_name, last_name, birthdate, phone_number
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (id_number, first_name, last_name, birthdate, phone_number),
            )
            trainer_id = cursor.lastrowid
            if certification_ids:
                valid_ids = {
                    row["id"]
                    for row in connection.execute("SELECT id FROM special_trainings").fetchall()
                }
                connection.executemany(
                    """
                    INSERT OR IGNORE INTO trainer_certifications (
                        trainer_id, special_training_id
                    ) VALUES (?, ?)
                    """,
                    [
                        (trainer_id, training_id)
                        for training_id in certification_ids
                        if training_id in valid_ids
                    ],
                )
            connection.commit()
    except sqlite3.IntegrityError:
        flash("A trainer with that National ID already exists.", "error")
        return admin_section_redirect("trainers")

    flash(f"Added trainer {first_name} {last_name}.", "success")
    return admin_section_redirect("trainers")


@app.route("/admin/trainers/<int:trainer_id>/remove", methods=["POST"])
@admin_required
def admin_remove_trainer(trainer_id):
    today = date.today().isoformat()
    with closing(get_connection(app.config["DATABASE"])) as connection:
        trainer = connection.execute(
            "SELECT id, first_name, last_name, removal_date FROM trainers WHERE id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None:
            flash("Trainer not found.", "error")
            return admin_section_redirect("trainers")
        if trainer["removal_date"] is not None:
            flash("This trainer has already been removed.", "error")
            return admin_section_redirect("trainers")

        connection.execute(
            "UPDATE trainers SET removal_date = ? WHERE id = ?",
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


@app.route("/admin/trainers/<int:trainer_id>/certifications", methods=["POST"])
@admin_required
def admin_update_trainer_certifications(trainer_id):
    new_cert_ids = parse_certification_ids(request.form)
    today = date.today().isoformat()

    with closing(get_connection(app.config["DATABASE"])) as connection:
        trainer = connection.execute(
            "SELECT id, first_name, last_name, removal_date FROM trainers WHERE id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None:
            flash("Trainer not found.", "error")
            return admin_section_redirect("trainers")
        if trainer["removal_date"] is not None:
            flash("Cannot update certifications for a removed trainer.", "error")
            return admin_section_redirect("trainers")

        valid_trainings = {
            row["id"]: row["name"]
            for row in connection.execute("SELECT id, name FROM special_trainings").fetchall()
        }
        new_cert_ids &= set(valid_trainings)

        current_cert_ids = {
            row["special_training_id"]
            for row in connection.execute(
                "SELECT special_training_id FROM trainer_certifications WHERE trainer_id = ?",
                (trainer_id,),
            ).fetchall()
        }
        removed_cert_ids = current_cert_ids - new_cert_ids

        for training_id in removed_cert_ids:
            conflict = connection.execute(
                """
                SELECT workout_date
                FROM workouts
                WHERE trainer_id = ? AND special_training_id = ? AND workout_date >= ?
                ORDER BY workout_date ASC
                LIMIT 1
                """,
                (trainer_id, training_id, today),
            ).fetchone()
            if conflict is not None:
                trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
                training_name = valid_trainings.get(training_id, "that special training")
                flash(
                    f"Cannot remove '{training_name}' certification from {trainer_name} "
                    f"while assigned to an upcoming workout on "
                    f"{format_display_date(conflict['workout_date'])}. Replace the trainer first.",
                    "error",
                )
                return admin_section_redirect("trainers")

        connection.execute(
            "DELETE FROM trainer_certifications WHERE trainer_id = ?",
            (trainer_id,),
        )
        if new_cert_ids:
            connection.executemany(
                """
                INSERT INTO trainer_certifications (trainer_id, special_training_id)
                VALUES (?, ?)
                """,
                [(trainer_id, training_id) for training_id in sorted(new_cert_ids)],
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
    raw_slot_id = request.form.get("slot_id", "").strip()
    raw_trainer_id = request.form.get("trainer_id", "").strip()
    raw_special_training_id = request.form.get("special_training_id", "").strip()

    if not workout_date or not raw_slot_id or not raw_trainer_id:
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

    try:
        slot_id = int(raw_slot_id)
        trainer_id = int(raw_trainer_id)
    except ValueError:
        flash("Invalid slot or trainer selection.", "error")
        return admin_section_redirect("workout-assignments")

    with closing(get_connection(app.config["DATABASE"])) as connection:
        slot = connection.execute(
            "SELECT id, day_of_week, day_name, start_time, end_time, workout_type FROM weekly_slots WHERE id = ?",
            (slot_id,),
        ).fetchone()
        if slot is None:
            flash("Selected weekly slot was not found.", "error")
            return admin_section_redirect("workout-assignments")

        selected_weekday = get_sunday_based_weekday(parsed_date)
        if selected_weekday != slot["day_of_week"]:
            actual_day = parsed_date.strftime("%A")
            flash(
                f"{format_display_date(workout_date)} is a {actual_day}, which does not match "
                f"the {slot['day_name']} {slot['start_time']}–{slot['end_time']} slot.",
                "error",
            )
            return admin_section_redirect("workout-assignments")

        trainer = connection.execute(
            "SELECT id, first_name, last_name, removal_date FROM trainers WHERE id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None or trainer["removal_date"] is not None:
            flash("Only active trainers can be assigned to new workouts.", "error")
            return admin_section_redirect("workout-assignments")

        special_training_id = None
        if slot["workout_type"] == "special":
            if not raw_special_training_id:
                flash("Select a special training type for a special workout slot.", "error")
                return admin_section_redirect("workout-assignments")
            try:
                special_training_id = int(raw_special_training_id)
            except ValueError:
                flash("Invalid special training selection.", "error")
                return admin_section_redirect("workout-assignments")

            special_training = connection.execute(
                "SELECT id, name FROM special_trainings WHERE id = ?",
                (special_training_id,),
            ).fetchone()
            if special_training is None:
                flash("Selected special training was not found in the catalog.", "error")
                return admin_section_redirect("workout-assignments")

            certified_active_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM trainer_certifications tc
                JOIN trainers t ON t.id = tc.trainer_id
                WHERE tc.special_training_id = ? AND t.removal_date IS NULL
                """,
                (special_training_id,),
            ).fetchone()[0]
            if certified_active_count == 0:
                flash(
                    f"Cannot schedule '{special_training['name']}' because no active trainer is certified for it.",
                    "error",
                )
                return admin_section_redirect("workout-assignments")

            is_certified = connection.execute(
                """
                SELECT 1
                FROM trainer_certifications
                WHERE trainer_id = ? AND special_training_id = ?
                """,
                (trainer_id, special_training_id),
            ).fetchone()
            if is_certified is None:
                trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
                flash(
                    f"{trainer_name} is not certified to lead '{special_training['name']}'.",
                    "error",
                )
                return admin_section_redirect("workout-assignments")

        try:
            connection.execute(
                """
                INSERT INTO workouts (
                    workout_date, slot_id, workout_type, special_training_id, trainer_id, admin_user_id
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    workout_date,
                    slot_id,
                    slot["workout_type"],
                    special_training_id,
                    trainer_id,
                    admin_user["id"],
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError:
            flash(
                f"A workout is already scheduled for {slot['day_name']} "
                f"{format_display_date(workout_date)} at {slot['start_time']}.",
                "error",
            )
            return admin_section_redirect("workout-assignments")

    trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
    flash(
        f"Assigned {trainer_name} to {slot['day_name']} {format_display_date(workout_date)} "
        f"({slot['start_time']}–{slot['end_time']}).",
        "success",
    )
    return admin_section_redirect("workout-assignments")


@app.route("/admin/workouts/<int:workout_id>/replace-trainer", methods=["POST"])
@admin_required
def admin_replace_workout_trainer(workout_id):
    admin_user = get_current_user()
    raw_trainer_id = request.form.get("trainer_id", "").strip()
    try:
        new_trainer_id = int(raw_trainer_id)
    except ValueError:
        flash("Select an active trainer to replace the current assignment.", "error")
        return admin_section_redirect("workout-assignments")

    today = date.today().isoformat()
    with closing(get_connection(app.config["DATABASE"])) as connection:
        workout = connection.execute(
            """
            SELECT w.id, w.workout_date, w.special_training_id, ws.workout_type, st.name AS training_name
            FROM workouts w
            JOIN weekly_slots ws ON ws.id = w.slot_id
            LEFT JOIN special_trainings st ON st.id = w.special_training_id
            WHERE w.id = ?
            """,
            (workout_id,),
        ).fetchone()
        if workout is None:
            flash("Workout not found.", "error")
            return admin_section_redirect("workout-assignments")
        if workout["workout_date"] < today:
            flash("Cannot replace the trainer on a past workout.", "error")
            return admin_section_redirect("workout-assignments")

        trainer = connection.execute(
            "SELECT id, first_name, last_name, removal_date FROM trainers WHERE id = ?",
            (new_trainer_id,),
        ).fetchone()
        if trainer is None or trainer["removal_date"] is not None:
            flash("Select an active trainer.", "error")
            return admin_section_redirect("workout-assignments")

        if workout["workout_type"] == "special" and workout["special_training_id"] is not None:
            is_certified = connection.execute(
                """
                SELECT 1
                FROM trainer_certifications
                WHERE trainer_id = ? AND special_training_id = ?
                """,
                (new_trainer_id, workout["special_training_id"]),
            ).fetchone()
            if is_certified is None:
                trainer_name = f"{trainer['first_name']} {trainer['last_name']}".strip()
                flash(
                    f"{trainer_name} is not certified to lead '{workout['training_name']}'.",
                    "error",
                )
                return admin_section_redirect("workout-assignments")

        connection.execute(
            "UPDATE workouts SET trainer_id = ?, admin_user_id = ? WHERE id = ?",
            (new_trainer_id, admin_user["id"], workout_id),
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
                INSERT INTO special_trainings (name, price, difficulty, max_participants)
                VALUES (?, ?, ?, ?)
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


@app.route("/admin/special-trainings/<int:training_id>/update", methods=["POST"])
@admin_required
def admin_update_special_training(training_id):
    values, error = parse_special_training_form(request.form)
    if error:
        flash(error, "error")
        return admin_section_redirect("special-trainings")

    try:
        with closing(get_connection(app.config["DATABASE"])) as connection:
            existing = connection.execute(
                "SELECT id FROM special_trainings WHERE id = ?",
                (training_id,),
            ).fetchone()
            if existing is None:
                flash("Special training not found.", "error")
                return admin_section_redirect("special-trainings")

            connection.execute(
                """
                UPDATE special_trainings
                SET name = ?, price = ?, difficulty = ?, max_participants = ?
                WHERE id = ?
                """,
                (
                    values["name"],
                    values["price"],
                    values["difficulty"],
                    values["max_participants"],
                    training_id,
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

    rounded_price = round(price, 2)
    with closing(get_connection(app.config["DATABASE"])) as connection:
        existing = connection.execute(
            "SELECT plan_name FROM membership_plans WHERE plan_name = ?",
            (plan_name,),
        ).fetchone()
        if existing is None:
            flash("Membership plan not found.", "error")
            return admin_section_redirect("membership-plans")

        connection.execute(
            "UPDATE membership_plans SET price = ? WHERE plan_name = ?",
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
    if user["health_declaration_signed"]:
        flash("Your health declaration is already signed.", "success")
        return redirect(url_for("trainee_profile"))

    if request.form.get("health_declaration_signed") != "1":
        flash("Please confirm and sign the health declaration toggle before saving.", "error")
        return redirect(url_for("trainee_profile"))

    with closing(get_connection(app.config["DATABASE"])) as connection:
        connection.execute(
            "UPDATE users SET health_declaration_signed = 1 WHERE id = ?",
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
        if not check_password_hash(user["password_hash"], current_password):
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

        with closing(get_connection(app.config["DATABASE"])) as connection:
            connection.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), user["id"]),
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
                "SELECT plan_name, duration_months, price FROM membership_plans WHERE plan_name = ?",
                (plan_name,),
            ).fetchone()
            if plan is None:
                flash("Please choose a valid membership plan.", "error")
                return redirect(url_for("trainee_purchase"))

            already_today = connection.execute(
                "SELECT 1 FROM purchases WHERE user_id = ? AND purchase_date = ?",
                (user["id"], today_iso),
            ).fetchone()
            if already_today is not None:
                flash(
                    "You have already completed a membership purchase today. "
                    "Additional renewals can be made starting tomorrow.",
                    "error",
                )
                return redirect(url_for("trainee_purchase"))

            latest_active_end = connection.execute(
                """
                SELECT MAX(end_date) AS max_end_date
                FROM purchases
                WHERE user_id = ? AND end_date >= ?
                """,
                (user["id"], today_iso),
            ).fetchone()["max_end_date"]

            if latest_active_end:
                start_date = date.fromisoformat(latest_active_end) + timedelta(days=1)
            else:
                start_date = today

            end_date = add_months(start_date, plan["duration_months"]) - timedelta(days=1)
            amount_paid = round(float(plan["price"]), 2)

            try:
                connection.execute(
                    """
                    INSERT INTO purchases (
                        user_id, plan_name, start_date, end_date, purchase_date, amount_paid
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
        membership = get_membership_summary(connection, user)
        plans = get_membership_plans_data(connection)
        latest_active_end = connection.execute(
            """
            SELECT MAX(end_date) AS max_end_date
            FROM purchases
            WHERE user_id = ? AND end_date >= ?
            """,
            (user["id"], today_iso),
        ).fetchone()["max_end_date"]
        next_start = (
            date.fromisoformat(latest_active_end) + timedelta(days=1)
            if latest_active_end
            else today
        )
        already_purchased_today = (
            connection.execute(
                "SELECT 1 FROM purchases WHERE user_id = ? AND purchase_date = ?",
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
                "amount_paid": format_shekel_price(row["amount_paid"]),
            }
            for row in connection.execute(
                """
                SELECT plan_name, start_date, end_date, purchase_date, amount_paid
                FROM purchases
                WHERE user_id = ?
                ORDER BY end_date DESC, id DESC
                LIMIT 5
                """,
                (user["id"],),
            ).fetchall()
        ]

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


SPECIAL_WORKOUT_IMAGES = (
    (("dressage",), "images/workouts/dressage_precision.svg"),
    (("jump", "hurdle", "obstacle", "fence"), "images/workouts/show_jumping_fundamentals.svg"),
    (("trail", "endurance", "cross", "outdoor"), "images/workouts/trail_endurance.svg"),
    (("cavaletti", "pole", "grid"), "images/workouts/cavaletti_polework.svg"),
    (("liberty", "ground", "trust", "lung", "in-hand"), "images/workouts/liberty_groundwork.svg"),
    (("pilates", "core", "seat", "posture"), "images/workouts/core_seat_pilates.svg"),
    (("balance", "mobility", "stretch", "yoga", "flexib"), "images/workouts/equine_balance_mobility.svg"),
)

DEFAULT_SPECIAL_WORKOUT_IMAGE = "images/workouts/dressage_precision.svg"


def get_special_workout_image(name):
    lowered = name.casefold()
    for keywords, static_path in SPECIAL_WORKOUT_IMAGES:
        if any(keyword in lowered for keyword in keywords):
            return url_for("static", filename=static_path)
    return url_for("static", filename=DEFAULT_SPECIAL_WORKOUT_IMAGE)


def time_to_minutes(raw_time):
    try:
        hours_str, mins_str = raw_time.split(":")
        return int(hours_str) * 60 + int(mins_str)
    except (ValueError, AttributeError):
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


def get_workouts_page_data(connection, access_state):
    today = date.today().isoformat()
    rows = connection.execute(
        """
        SELECT
            w.id,
            w.workout_date,
            w.special_training_id,
            ws.day_name,
            ws.start_time,
            ws.end_time,
            ws.workout_type,
            st.name AS special_training_name,
            st.difficulty AS special_training_difficulty,
            st.max_participants AS special_training_max_participants,
            st.price AS special_training_price,
            t.first_name AS trainer_first_name,
            t.last_name AS trainer_last_name,
            COUNT(wr.id) AS active_registrations
        FROM workouts w
        JOIN weekly_slots ws ON ws.id = w.slot_id
        JOIN trainers t ON t.id = w.trainer_id
        LEFT JOIN special_trainings st ON st.id = w.special_training_id
        LEFT JOIN workout_registrations wr
            ON wr.workout_id = w.id AND wr.status = 'active'
        WHERE w.workout_date >= ?
        GROUP BY w.id
        ORDER BY w.workout_date ASC, ws.start_time ASC
        """,
        (today,),
    ).fetchall()

    grouped = {}
    for row in rows:
        is_special = (
            row["workout_type"] == "special"
            and row["special_training_id"] is not None
            and bool(row["special_training_name"])
        )
        if is_special:
            group_key = f"special-{row['special_training_id']}"
            type_name = row["special_training_name"]
            category = "special"
            image_url = get_special_workout_image(type_name)
            difficulty = row["special_training_difficulty"]
            difficulty_label = DIFFICULTY_LABELS.get(difficulty, f"Level {difficulty}")
            difficulty_display = f"Level {difficulty} / 5 · {difficulty_label}"
            max_participants = row["special_training_max_participants"]
            price_display = f"₪{row['special_training_price']:,.2f} · 2 free/mo included"
        else:
            group_key = "regular"
            type_name = "Beginner Horseback Riding" if access_state == 1 else "Regular Workout"
            category = "regular"
            image_url = None
            difficulty = None
            difficulty_label = "All Levels"
            difficulty_display = "All Levels · Standard Pace"
            max_participants = 20
            price_display = "Included in membership"

        if group_key not in grouped:
            base_group = {
                "key": group_key,
                "name": type_name,
                "workout_type": category,
                "image_url": image_url,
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
        formatted_date = format_display_date(row["workout_date"])
        if row["workout_date"] not in group["_seen_dates"]:
            group["_seen_dates"].add(row["workout_date"])
            group["dates"].append({
                "iso": row["workout_date"],
                "display": formatted_date,
                "day_name": row["day_name"],
            })

        if access_state >= 2:
            trainer_name = f"{row['trainer_first_name']} {row['trainer_last_name']}".strip()
            session_item = {
                "id": row["id"],
                "date_iso": row["workout_date"],
                "date_display": formatted_date,
                "day_name": row["day_name"],
                "start_time": row["start_time"],
                "end_time": row["end_time"],
                "start_minutes": time_to_minutes(row["start_time"]),
                "end_minutes": time_to_minutes(row["end_time"]),
                "time_range": f"{row['start_time']}–{row['end_time']}",
                "trainer_name": trainer_name,
                "info_sentence": group["description"],
            }
            if access_state >= 3:
                active_registrations = row["active_registrations"] or 0
                available_spots = max(0, max_participants - active_registrations)
                session_item["difficulty"] = difficulty
                session_item["difficulty_label"] = difficulty_label
                session_item["difficulty_display"] = difficulty_display
                session_item["max_participants"] = max_participants
                session_item["available_spots"] = available_spots
                session_item["price_display"] = price_display
            group["sessions"].append(session_item)

    workout_types = sorted(
        grouped.values(),
        key=lambda item: (0 if item["workout_type"] == "regular" else 1, item["name"].casefold()),
    )
    for item in workout_types:
        item.pop("_seen_dates", None)
        item["dates_iso_csv"] = ",".join(d["iso"] for d in item["dates"])
        if access_state >= 3:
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

        workout_types = get_workouts_page_data(connection, access_state)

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


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run()
