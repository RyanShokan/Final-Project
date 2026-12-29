"""SQL queries behind the admin reports.

Income report: memberships count in the month they were bought. Extra workouts are special workouts that
were paid for, and count in the month of the registration. Payments are never refunded, so
extra workouts that were cancelled later are still income.

Special workouts report: only active registrations count, in the month of the workout itself.

Best trainer report: only workouts that already took place count as taught.

New members report: a trainee counts once, in the month of their first membership purchase ever.
"""

import math
from datetime import timedelta

INCOME_TYPES = {
    "annual": {"label": "Annual memberships", "count_label": "Memberships"},
    "monthly": {"label": "Monthly memberships", "count_label": "Memberships"},
    "extra": {"label": "Extra workouts", "count_label": "Workouts"},
}

# Every payment as one row: who paid, what for, in which month, and how much.
PAYMENTS_CTE = """
    WITH payments AS (
        SELECT p.trainee_id,
               CASE sp.duration_months WHEN 12 THEN 'annual' ELSE 'monthly' END AS income_type,
               substr(p.purchase_date, 1, 7) AS month,
               p.actual_amount_paid AS amount
        FROM Purchase p
        JOIN Subscription_Plan sp ON sp.plan_name = p.plan_name
        UNION ALL
        SELECT r.trainee_id, 'extra', substr(r.registration_datetime, 1, 7), r.actual_amount_paid
        FROM Registration r
        WHERE r.actual_amount_paid > 0
    )
"""

MONTHS_SQL = PAYMENTS_CTE + "SELECT DISTINCT month FROM payments ORDER BY month DESC"

INCOME_BY_TYPE_SQL = PAYMENTS_CTE + """
    SELECT income_type, SUM(amount) AS total, COUNT(DISTINCT trainee_id) AS users
    FROM payments
    WHERE month = :month
    GROUP BY income_type
"""

BUYERS_SQL = PAYMENTS_CTE + """
    SELECT t.first_name || ' ' || t.last_name AS name, t.email,
           COUNT(*) AS purchases, SUM(p.amount) AS total
    FROM payments p
    JOIN Trainee t ON t.trainee_id = p.trainee_id
    WHERE p.month = :month AND p.income_type = :income_type
    GROUP BY t.trainee_id, t.first_name, t.last_name, t.email
    ORDER BY {order}
"""

# Orders for the list of buyers, always from the highest to the lowest.
BUYER_ORDERS = {
    "paid": "total DESC, purchases DESC, name",
    "workouts": "purchases DESC, total DESC, name",
}


# Left half of the horseshoe chart as cubic curves, from the open top down to the middle
# of the bottom, in a 500 x 492 drawing. The right half is its mirror image.
HORSESHOE_WIDTH = 500
HORSESHOE_GAP = 13
HORSESHOE_OUTER = (
    ((129, 5), (50, 75), (5, 170), (5, 255)),
    ((5, 255), (5, 390), (105, 487), (250, 487)),
)
HORSESHOE_INNER = (
    ((157, 33), (95, 100), (65, 185), (65, 252)),
    ((65, 252), (65, 350), (140, 421), (250, 421)),
)


def _horseshoe_edge(curves, steps=60):
    """Points along one edge of the horseshoe, from the left tip to the right tip."""
    left = [curves[0][0]]
    for p0, p1, p2, p3 in curves:
        for step in range(1, steps + 1):
            t = step / steps
            weights = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
            left.append(tuple(
                sum(weight * point[axis] for weight, point in zip(weights, (p0, p1, p2, p3)))
                for axis in (0, 1)
            ))
    return left + [(HORSESHOE_WIDTH - x, y) for x, y in reversed(left[:-1])]


def build_horseshoe(amounts):
    """SVG paths that split the horseshoe in proportion to the amounts; None for a zero amount."""
    outer = _horseshoe_edge(HORSESHOE_OUTER)
    inner = _horseshoe_edge(HORSESHOE_INNER)
    middle = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(outer, inner)]
    distances = [0]
    for previous, point in zip(middle, middle[1:]):
        distances.append(distances[-1] + math.dist(previous, point))

    def point_at(edge, distance):
        for index in range(1, len(distances)):
            if distance <= distances[index] or index == len(distances) - 1:
                start, end = distances[index - 1], distances[index]
                ratio = min(1, (distance - start) / (end - start))
                return tuple(a + (b - a) * ratio for a, b in zip(edge[index - 1], edge[index]))

    def slice_path(start, end):
        inside = [i for i, distance in enumerate(distances) if start < distance < end]
        points = [point_at(outer, start), *(outer[i] for i in inside), point_at(outer, end)]
        points += [point_at(inner, end), *(inner[i] for i in reversed(inside)), point_at(inner, start)]
        return "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points) + "Z"

    total = sum(amounts)
    gaps = HORSESHOE_GAP * (sum(amount > 0 for amount in amounts) - 1)
    paths, position = [], 0
    for amount in amounts:
        if amount <= 0:
            paths.append(None)
            continue
        length = (distances[-1] - gaps) * amount / total
        paths.append(slice_path(position, position + length))
        position += length + HORSESHOE_GAP
    return paths


def get_income_months(connection, current_month):
    """Months that can be chosen, newest first. The current month is always included."""
    months = {row["month"] for row in connection.execute(MONTHS_SQL).fetchall()}
    return sorted(months | {current_month}, reverse=True)


def get_income_report(connection, month, selected_type=None, sort="paid"):
    """Income of one month by type, plus the buyers of the selected type in the chosen order."""
    rows = {
        row["income_type"]: row
        for row in connection.execute(INCOME_BY_TYPE_SQL, {"month": month}).fetchall()
    }
    types = [
        {
            "id": type_id,
            **details,
            "total": rows[type_id]["total"] if type_id in rows else 0,
            "users": rows[type_id]["users"] if type_id in rows else 0,
        }
        for type_id, details in INCOME_TYPES.items()
    ]
    total = sum(item["total"] for item in types)
    for item, path in zip(types, build_horseshoe([item["total"] for item in types])):
        item["path"] = path
        item["share_percent"] = 100 * item["total"] / total if total else 0

    buyers = []
    if selected_type is not None:
        # The order comes from the fixed BUYER_ORDERS list, never from user input.
        sql = BUYERS_SQL.replace("{order}", BUYER_ORDERS[sort])
        params = {"month": month, "income_type": selected_type}
        buyers = [dict(row) for row in connection.execute(sql, params).fetchall()]
    return {
        "total": total,
        "empty_path": None if total else build_horseshoe([1])[0],
        "types": types,
        "selected": next((item for item in types if item["id"] == selected_type), None),
        "buyers": buyers,
    }


# Active registrations for special workouts: who applied, to which workout, and when it takes place.
SPECIAL_CTE = """
    WITH special AS (
        SELECT r.trainee_id, w.workout_name,
               substr(w.workout_date, 1, 7) AS month,
               substr(w.workout_date, 1, 4) AS year
        FROM Registration r
        JOIN Workout w ON w.workout_date = r.workout_date AND w.start_time = r.start_time
        WHERE w.workout_name IS NOT NULL AND r.registration_status = 'active'
    )
"""

SPECIAL_YEARS_SQL = SPECIAL_CTE + "SELECT DISTINCT year FROM special"

# Workouts with the most people first in each month; more registrations break a tie, then the name.
POPULARITY_SQL = SPECIAL_CTE + """
    SELECT month, workout_name,
           COUNT(DISTINCT trainee_id) AS people, COUNT(*) AS registrations
    FROM special
    WHERE year = :year
    GROUP BY month, workout_name
    ORDER BY month, people DESC, registrations DESC, workout_name
"""

# Every special workout type in one month, including types nobody applied to.
MONTH_WORKOUTS_SQL = SPECIAL_CTE + """
    SELECT sw.workout_name, COUNT(DISTINCT s.trainee_id) AS people
    FROM Special_Workout sw
    LEFT JOIN special s ON s.workout_name = sw.workout_name AND s.month = :month
    GROUP BY sw.workout_name
    ORDER BY people DESC, COUNT(s.trainee_id) DESC, sw.workout_name
"""

APPLICANTS_SQL = SPECIAL_CTE + """
    SELECT t.first_name || ' ' || t.last_name AS name, t.email, COUNT(*) AS times_in_year
    FROM special s
    JOIN Trainee t ON t.trainee_id = s.trainee_id
    WHERE s.year = :year AND s.workout_name = :workout_name
    GROUP BY t.trainee_id, t.first_name, t.last_name, t.email
    HAVING SUM(s.month = :month) > 0
    ORDER BY times_in_year DESC, name
"""


def get_special_workout_years(connection, current_year):
    """Years that can be chosen, newest first. The current year is always included."""
    years = {row["year"] for row in connection.execute(SPECIAL_YEARS_SQL).fetchall()}
    return sorted(years | {current_year}, reverse=True)


def get_special_workouts_report(connection, year, selected_month=None, selected_workout=None):
    """The most popular special workout of each month.

    A selected month adds all its workouts; a selected workout in it adds who applied to it.
    """
    by_month = {}
    for row in connection.execute(POPULARITY_SQL, {"year": year}).fetchall():
        by_month.setdefault(row["month"], []).append(row)
    largest = max((rows[0]["people"] for rows in by_month.values()), default=0)

    months = []
    for number in range(1, 13):
        month = f"{year}-{number:02d}"
        item = {"month": month, "workout_name": None}
        if month in by_month:
            top, *others = by_month[month]
            item.update(
                workout_name=top["workout_name"],
                people=top["people"],
                bar_percent=100 * top["people"] / largest,
                tied_with=[row["workout_name"] for row in others if row["people"] == top["people"]],
            )
        months.append(item)

    selected = next(
        (item for item in months if item["month"] == selected_month and item["workout_name"]), None
    )
    applicants, month_workouts, workout_name = [], [], None
    if selected is not None:
        month_workouts = [
            dict(row)
            for row in connection.execute(MONTH_WORKOUTS_SQL, {"month": selected["month"]}).fetchall()
        ]
        if any(row["workout_name"] == selected_workout and row["people"] for row in month_workouts):
            workout_name = selected_workout
            params = {"year": year, "month": selected["month"], "workout_name": workout_name}
            applicants = [dict(row) for row in connection.execute(APPLICANTS_SQL, params).fetchall()]
    return {
        "months": months,
        "selected": selected,
        "month_workouts": month_workouts,
        "workout_name": workout_name,
        "applicants": applicants,
    }


# Workouts whose end time has passed, with the trainer who taught them.
TAUGHT_CTE = """
    WITH taught AS (
        SELECT trainer_id, workout_name, substr(workout_date, 1, 7) AS month
        FROM Workout
        WHERE workout_date || ' ' || start_time <= :latest_start
    )
"""

TAUGHT_MONTHS_SQL = TAUGHT_CTE + "SELECT DISTINCT month FROM taught"

# Only trainers who taught in the month, including ones removed since.
TRAINERS_SQL = TAUGHT_CTE + """
    SELECT t.trainer_id, t.first_name || ' ' || t.last_name AS name,
           COUNT(w.trainer_id) AS workouts,
           COUNT(w.workout_name) AS special_workouts,
           COUNT(w.trainer_id) - COUNT(w.workout_name) AS regular_workouts
    FROM Trainer t
    JOIN taught w ON w.trainer_id = t.trainer_id AND w.month = :month
    GROUP BY t.trainer_id, t.first_name, t.last_name
    ORDER BY workouts DESC, name
"""


# How many workouts of each type one trainer taught in a month. Regular workouts have no name.
TRAINER_WORKOUTS_SQL = TAUGHT_CTE + """
    SELECT COALESCE(workout_name, 'Regular Workout') AS workout_type, COUNT(*) AS workouts
    FROM taught
    WHERE month = :month AND trainer_id = :trainer_id
    GROUP BY workout_name
    ORDER BY workouts DESC, workout_type
"""


def _taught_params(now, duration_minutes):
    # A workout is over when it started at least one workout length ago.
    latest_start = now - timedelta(minutes=duration_minutes)
    return {"latest_start": latest_start.strftime("%Y-%m-%d %H:%M:%S")}


def get_taught_months(connection, now, duration_minutes):
    """Months with workouts that took place, newest first, always with the current month."""
    rows = connection.execute(TAUGHT_MONTHS_SQL, _taught_params(now, duration_minutes)).fetchall()
    return sorted({row["month"] for row in rows} | {now.strftime("%Y-%m")}, reverse=True)


def get_best_trainer_report(connection, month, now, duration_minutes, selected_id=None):
    """Workouts taught by each trainer in one month, from the most to the fewest.

    A selected trainer adds the workouts they taught, by type.
    """
    params = {**_taught_params(now, duration_minutes), "month": month}
    trainers = [dict(row) for row in connection.execute(TRAINERS_SQL, params).fetchall()]
    most = max((trainer["workouts"] for trainer in trainers), default=0)
    for trainer in trainers:
        trainer["is_best"] = most > 0 and trainer["workouts"] == most
        trainer["bar_percent"] = 100 * trainer["workouts"] / most if most else 0

    selected = next(
        (item for item in trainers if item["trainer_id"] == selected_id), None
    )
    workout_types = []
    if selected is not None:
        params["trainer_id"] = selected_id
        workout_types = [dict(row) for row in connection.execute(TRAINER_WORKOUTS_SQL, params).fetchall()]
    return {
        "trainers": trainers,
        "best": [trainer for trainer in trainers if trainer["is_best"]],
        "selected": selected,
        "workout_types": workout_types,
    }


# The first membership each trainee ever bought. Renewals have an earlier purchase, so they are left out.
FIRST_PURCHASE_CTE = """
    WITH first_purchase AS (
        SELECT p.trainee_id, p.plan_name, p.purchase_date,
               substr(p.purchase_date, 1, 7) AS month
        FROM Purchase p
        WHERE NOT EXISTS (
            SELECT 1
            FROM Purchase earlier
            WHERE earlier.trainee_id = p.trainee_id AND earlier.purchase_date < p.purchase_date
        )
    )
"""

NEW_MEMBER_YEARS_SQL = FIRST_PURCHASE_CTE + "SELECT DISTINCT substr(month, 1, 4) AS year FROM first_purchase"

NEW_MEMBERS_BY_MONTH_SQL = FIRST_PURCHASE_CTE + """
    SELECT f.month, COUNT(*) AS members,
           SUM(CASE WHEN sp.duration_months = 12 THEN 1 ELSE 0 END) AS annual,
           SUM(CASE WHEN sp.duration_months = 12 THEN 0 ELSE 1 END) AS monthly
    FROM first_purchase f
    JOIN Subscription_Plan sp ON sp.plan_name = f.plan_name
    WHERE substr(f.month, 1, 4) = :year
    GROUP BY f.month
"""

NEW_MEMBERS_SQL = FIRST_PURCHASE_CTE + """
    SELECT t.first_name || ' ' || t.last_name AS name, t.email, f.plan_name, f.purchase_date
    FROM first_purchase f
    JOIN Trainee t ON t.trainee_id = f.trainee_id
    WHERE f.month = :month
    ORDER BY f.purchase_date, name
"""


def get_new_member_years(connection, current_year):
    """Years that can be chosen, newest first. The current year is always included."""
    years = {row["year"] for row in connection.execute(NEW_MEMBER_YEARS_SQL).fetchall()}
    return sorted(years | {current_year}, reverse=True)


def get_new_members_report(connection, year, selected_month=None):
    """New members in each month of a year, plus who joined in the selected month."""
    rows = {
        row["month"]: dict(row)
        for row in connection.execute(NEW_MEMBERS_BY_MONTH_SQL, {"year": year}).fetchall()
    }
    most = max((row["members"] for row in rows.values()), default=0)
    months = []
    for number in range(1, 13):
        month = f"{year}-{number:02d}"
        item = rows.get(month, {"month": month, "members": 0, "annual": 0, "monthly": 0})
        item["bar_percent"] = 100 * item["members"] / most if most else 0
        months.append(item)

    selected = next((item for item in months if item["month"] == selected_month and item["members"]), None)
    new_members = []
    if selected is not None:
        new_members = [
            dict(row) for row in connection.execute(NEW_MEMBERS_SQL, {"month": selected_month}).fetchall()
        ]
    return {
        "months": months,
        "total": sum(item["members"] for item in months),
        "selected": selected,
        "new_members": new_members,
    }
