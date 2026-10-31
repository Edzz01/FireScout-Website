import os

from flask import Blueprint, render_template, request, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import login_user, logout_user, current_user

from database import db
from models import User
from session_lock import acquire_system_lock, release_system_lock

auth_bp = Blueprint("auth", __name__)


def registration_open():
    """Sign-up is closed unless the server was started with ALLOW_REGISTER=1.

    Keep it closed whenever the site is reachable from the internet (for
    example through Tailscale Funnel), otherwise anyone with the link could
    create an account and drive the robot. To add an account, start the site
    locally with ALLOW_REGISTER=1, register, then restart without it.
    """
    return os.environ.get("ALLOW_REGISTER") == "1"


@auth_bp.route("/")
def home():
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form["username"]
        password = request.form["password"]

        user = User.query.filter_by(username=username).first()

        if user and check_password_hash(user.password, password):

            # Check if another user is currently using FireScout
            if not acquire_system_lock(user.id):
                flash(
                    "The FireScout system is currently being used by another user. Please try again later.",
                    "error"
                )
                return redirect(url_for("auth.login"))

            login_user(user)

            return redirect(url_for("dashboard.dashboard"))

        flash("Invalid username or password.", "error")

    return render_template("login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():

    if not registration_open():
        flash("Registration is closed. Ask the administrator for an account.", "error")
        return redirect(url_for("auth.login"))

    if request.method == "POST":

        username = request.form["username"]
        password = request.form["password"]

        existing = User.query.filter_by(username=username).first()

        if existing:
            flash("Username already exists.", "error")
            return redirect(url_for("auth.register"))

        user = User(
            username=username,
            password=generate_password_hash(password)
        )

        db.session.add(user)
        db.session.commit()

        flash("Registration successful. Please log in.", "success")

        return redirect(url_for("auth.login"))

    return render_template("register.html")


@auth_bp.route("/logout")
def logout():

    if current_user.is_authenticated:
        release_system_lock(current_user.id)

    logout_user()

    return redirect(url_for("auth.login"))
