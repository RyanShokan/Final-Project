import os
import secrets
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from flask import Flask, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_connection, initialize_database


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get(
    "FITTAU_DATABASE",
    str(Path(app.instance_path) / "fittau.sqlite"),
)
initialize_database(app.config["DATABASE"])


@app.route("/")
def home():
    return render_template("base.html")


@app.route("/login", methods=["GET", "POST"])
@app.route("/login.html", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().casefold()
        password = request.form.get("password", "")

        if not email or not password:
            return redirect(url_for("login", error="missing_fields"))
        else:
            with closing(get_connection(app.config["DATABASE"])) as connection:
                user = connection.execute(
                    "SELECT id, password_hash, approved FROM users WHERE email = ?",
                    (email,),
                ).fetchone()

            if user is None or not check_password_hash(user["password_hash"], password):
                return redirect(url_for("login", error="invalid_credentials"))
            elif not user["approved"]:
                return redirect(url_for("login", error="approval_required"))
            else:
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("home"))

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
@app.route("/register.html", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        id_number = request.form.get("id_number", "").strip()
        email = request.form.get("email", "").strip().casefold()
        password = request.form.get("password", "")
        birthdate = request.form.get("birthdate", "").strip()
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        city = request.form.get("city", "").strip()
        street = request.form.get("street", "").strip()
        house_number = request.form.get("house_number", "").strip()
        health_declaration_signed = int(
            request.form.get("health_declaration_signed") == "1"
        )

        if not all((id_number, email, password, birthdate, first_name, last_name, city, street, house_number)):
            return redirect(url_for("register", notice="required_fields"))
        if len(id_number) > 32:
            return redirect(url_for("register", notice="invalid_id"))
        if not email or "@" not in email or any(character.isspace() for character in email):
            return redirect(url_for("register", notice="invalid_email"))
        if len(password) < 8:
            return redirect(url_for("register", notice="password_too_short"))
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

        try:
            with closing(get_connection(app.config["DATABASE"])) as connection:
                connection.execute(
                    """
                    INSERT INTO users (
                        id_number, email, password_hash, birthdate, first_name,
                        last_name, city, street, house_number,
                        health_declaration_signed
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        id_number,
                        email,
                        generate_password_hash(password),
                        birthdate,
                        first_name,
                        last_name,
                        city,
                        street,
                        house_number,
                        health_declaration_signed,
                    ),
                )
                connection.commit()
        except sqlite3.IntegrityError:
            return redirect(url_for("register", notice="account_exists"))
        return redirect(url_for("register", notice="account_created"))

    return render_template("register.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run()
