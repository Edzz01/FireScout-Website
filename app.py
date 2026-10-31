import os

from flask import Flask, render_template

from flask_login import LoginManager, current_user

from flask_socketio import SocketIO

from werkzeug.security import generate_password_hash

from config import Config

from database import db

from models import User

import bridge_client
from session_lock import refresh_system_lock


# ============================================================
# FLASK APPLICATION
# ============================================================

app = Flask(__name__)
app.config.from_object(Config)

# Database
db.init_app(app)

# Flask-SocketIO
# Use threading because Render's Gunicorn worker is gthread.
socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*"
)

# Login manager
login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.init_app(app)


# ---------------------------------------------------------
# KEEP SINGLE-USER SESSION LOCK ALIVE
# ---------------------------------------------------------

@app.before_request
def keep_session_lock_alive():

    if current_user.is_authenticated:
        refresh_system_lock(current_user.id)


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


# ============================================================
# ERROR HANDLERS
# ============================================================

@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


# ============================================================
# BLUEPRINTS
# ============================================================

from routes.auth import auth_bp
from routes.dashboard import dashboard_bp

app.register_blueprint(auth_bp)
app.register_blueprint(dashboard_bp)


# ---------------------------------------------------------
# ACCOUNTS FROM THE ENVIRONMENT (for hosts that wipe files)
# ---------------------------------------------------------

def seed_users():
    """
    Create login accounts from the SEED_USERS environment variable,
    for example:   SEED_USERS=admin:MyPassword1,guest:AnotherOne2

    Free hosts such as Render erase the database file every time the
    site restarts or wakes from sleep, which would delete every account
    (and registration is closed on the public site). Recreating the
    accounts at startup means you can always log in.

    Accounts that already exist are left alone. Usernames and passwords
    must not contain a comma, and the username must not contain a colon.
    """

    created = 0

    for entry in os.environ.get("SEED_USERS", "").split(","):

        if ":" not in entry:
            continue

        username, password = entry.split(":", 1)

        username = username.strip()
        password = password.strip()

        if not username or not password:
            continue

        if User.query.filter_by(username=username).first():
            continue

        db.session.add(
            User(
                username=username,
                password=generate_password_hash(password)
            )
        )

        created += 1

    if created:
        db.session.commit()
        app.logger.info("Created %d account(s) from SEED_USERS", created)

with app.app_context():
    db.create_all()
    seed_users()


# ---------------------------------------------------------
# LAST-KNOWN-GOOD ROBOT TELEMETRY
# ---------------------------------------------------------

# Last-known-good telemetry. Kept around so a momentary web_bridge outage
# doesn't blank the dashboard back to zeros — it just stops updating
# (see "connected") until the bridge answers again.

robot_data = {
    "battery": None,
    "temperature": None,
    "distance": None,
    "mode": "UNKNOWN",
    "fire": False,
    "confidence": 0,
    "connected": False,
}


_MAX_TOPIC_AGE = 5.0  # seconds — matches STALE_AFTER in the dashboard


def _topic_value(topics_by_name, name):
    """
    Latest value for a ROS topic from a /api/snapshot response, or
    None if the topic is missing or hasn't published recently.
    """

    t = topics_by_name.get(name)

    if not t or t.get("age") is None or t["age"] > _MAX_TOPIC_AGE:
        return None

    return t["value"]


def _extract_battery(status_text):
    """
    robot_status.py publishes '/robot/status' as free text like
    'Battery: 94.2% | Temperature: ...'. Pull the number back out of it.

    Returns None if there's nothing to parse (leaves robot_data as-is).
    """

    import re

    if not isinstance(status_text, str):
        return None

    match = re.search(r"Battery:\s*([\d.]+)", status_text)

    return float(match.group(1)) if match else None


def update_robot():
    """
    Background loop that pulls live telemetry from the FireScout ROS web
    bridge (web_bridge.py, run separately via `ros2 run firescout_robot
    web_bridge`) and pushes it to connected dashboards over Socket.IO.

    This process never imports rclpy or talks to ROS directly — the
    bridge is the only thing that does. This loop polls the bridge's
    plain HTTP API from a background task.
    """

    while True:

        try:

            snapshot = bridge_client.get_snapshot()

            topics = {
                t["name"]: t
                for t in snapshot["topics"]
            }

            temperature = _topic_value(
                topics,
                "/sensor/temperature"
            )

            u1 = _topic_value(
                topics,
                "/sensor/ultrasonic_1"
            )

            u2 = _topic_value(
                topics,
                "/sensor/ultrasonic_2"
            )

            readings = [
                d
                for d in (u1, u2)
                if isinstance(d, (int, float)) and d < 999
            ]

            battery = _extract_battery(
                _topic_value(
                    topics,
                    "/robot/status"
                )
            )

            fire = _topic_value(
                topics,
                "/fire/detected"
            )

            confidence = _topic_value(
                topics,
                "/fire/confidence"
            )

            mode = _topic_value(
                topics,
                "/robot/action"
            )


            if temperature is not None:
                robot_data["temperature"] = round(
                    temperature,
                    1
                )


            if readings:
                robot_data["distance"] = round(
                    min(readings),
                    1
                )


            if battery is not None:
                robot_data["battery"] = round(
                    battery,
                    1
                )


            if fire is not None:
                robot_data["fire"] = bool(fire)


            if confidence is not None:

                # web_bridge reports confidence as 0.0-1.0;
                # the old simulated value was a 0-100 percentage,
                # so scale it the same way for anything the template
                # already expects.

                robot_data["confidence"] = round(
                    confidence * 100,
                    1
                )


            if mode is not None:
                robot_data["mode"] = mode


            robot_data["connected"] = True


            socketio.emit(
                "robot_update",
                robot_data
            )


            # Full graph (every node + every topic), additive and separate
            # from robot_update so the existing dashboard keeps working
            # untouched even if nothing listens for this yet.

            socketio.emit(
                "robot_snapshot",
                snapshot
            )


        except bridge_client.BridgeUnavailable as e:

            if robot_data["connected"]:

                app.logger.warning(
                    "Lost connection to web bridge: %s",
                    e
                )

            robot_data["connected"] = False

            socketio.emit(
                "robot_update",
                robot_data
            )


        socketio.sleep(1)

_background_task_started = False


def start_background_tasks():
    global _background_task_started

    if not _background_task_started:
        socketio.start_background_task(update_robot)
        _background_task_started = True


# Start the telemetry task.
start_background_tasks()


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

# ---------------------------------------------------------
# START FLASK / SOCKET.IO SERVER
# ---------------------------------------------------------
# On Render this block is not used: gunicorn imports `app` directly
# (see the start command in the instructions). It only runs when you
# start the site on your own PC with `python app.py`.

if __name__ == "__main__":

    # use_reloader=False keeps the telemetry loop from being started
    # twice (Flask's auto-reloader re-runs this whole file in a
    # subprocess when it's on).
    #
    # debug is OFF unless you set FLASK_DEBUG=1. With debug on, Flask
    # serves Werkzeug's interactive debugger, which must never be
    # reachable from the internet.

    socketio.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
        use_reloader=False
    )
