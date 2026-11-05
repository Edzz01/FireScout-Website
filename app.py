
import os
import re
import threading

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

# Database initialization
db.init_app(app)


# ============================================================
# FLASK-SOCKETIO
# ============================================================

socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*",
    logger=False,
    engineio_logger=False
)


# ============================================================
# LOGIN MANAGER
# ============================================================

login_manager = LoginManager()

login_manager.login_view = "auth.login"
login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


# ============================================================
# SINGLE-USER SESSION LOCK
# ============================================================

@app.before_request
def keep_session_lock_alive():

    if current_user.is_authenticated:
        refresh_system_lock(current_user.id)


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


# ============================================================
# ACCOUNT SEEDING
# ============================================================

def seed_users():
    """
    Create initial accounts from the SEED_USERS environment variable.

    Example:
        SEED_USERS=admin:MyPassword1,guest:AnotherPassword2

    Existing usernames are not overwritten.

    Usernames and passwords must not contain commas.
    Usernames must not contain colons.
    """

    created = 0

    entries = os.environ.get(
        "SEED_USERS",
        ""
    ).split(",")

    for entry in entries:

        if ":" not in entry:
            continue

        username, password = entry.split(":", 1)

        username = username.strip()
        password = password.strip()

        if not username or not password:
            continue

        existing_user = User.query.filter_by(
            username=username
        ).first()

        if existing_user:
            continue

        user = User(
            username=username,
            password=generate_password_hash(password)
        )

        db.session.add(user)
        created += 1

    if created:
        db.session.commit()

        app.logger.info(
            "Created %d account(s) from SEED_USERS",
            created
        )


# ============================================================
# DATABASE INITIALIZATION
# ============================================================

with app.app_context():

    try:
        db.create_all()
        seed_users()

        app.logger.info(
            "Database initialization completed successfully."
        )

    except Exception:
        db.session.rollback()

        app.logger.exception(
            "Database initialization failed."
        )

        raise

    finally:
        db.session.remove()


# ============================================================
# ROBOT TELEMETRY
# ============================================================

robot_data = {
    "battery": None,
    "temperature": None,
    "distance": None,
    "mode": "UNKNOWN",
    "fire": False,
    "confidence": 0,
    "connected": False
}


# Maximum permitted ROS topic age, in seconds.
_MAX_TOPIC_AGE = 5.0


# ============================================================
# TELEMETRY HELPERS
# ============================================================

def _topic_value(topics_by_name, name):
    """
    Return the latest ROS topic value.

    Ignore missing or stale topics.
    """

    topic = topics_by_name.get(name)

    if not topic:
        return None

    age = topic.get("age")

    if age is None:
        return None

    try:
        if float(age) > _MAX_TOPIC_AGE:
            return None
    except (TypeError, ValueError):
        return None

    return topic.get("value")


def _extract_battery(status_text):
    """
    Extract battery percentage from robot status text.

    Example:
        Battery: 94.2% | Temperature: 31.0 C

    Returns None if no battery value is available.
    """

    if not isinstance(status_text, str):
        return None

    match = re.search(
        r"Battery:\s*([\d.]+)",
        status_text
    )

    if not match:
        return None

    try:
        return float(match.group(1))
    except ValueError:
        return None


def _valid_number(value):
    """
    Check whether a value is a valid numeric reading.
    """

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
    )


# ============================================================
# ROBOT TELEMETRY BACKGROUND TASK
# ============================================================

def update_robot():
    """
    Poll the Raspberry Pi ROS web bridge.

    The Flask application does not directly import rclpy.
    ROS communication is handled by the separate web bridge.

    Expected bridge:
        http://RASPBERRY_PI_ADDRESS:5001

    The bridge URL is configured in bridge_client.py or through
    the WEB_BRIDGE_URL environment variable.
    """

    app.logger.info(
        "FireScout telemetry background task started."
    )

    while True:

        try:

            snapshot = bridge_client.get_snapshot()

            if not isinstance(snapshot, dict):
                raise ValueError(
                    "Invalid snapshot returned by ROS web bridge."
                )

            topic_list = snapshot.get("topics", [])

            if not isinstance(topic_list, list):
                raise ValueError(
                    "Invalid topics list returned by ROS web bridge."
                )

            topics = {
                topic["name"]: topic
                for topic in topic_list
                if isinstance(topic, dict)
                and topic.get("name")
            }

            # ------------------------------------------------
            # TEMPERATURE
            # ------------------------------------------------

            temperature = _topic_value(
                topics,
                "/sensor/temperature"
            )

            if _valid_number(temperature):
                robot_data["temperature"] = round(
                    float(temperature),
                    1
                )

            # ------------------------------------------------
            # ULTRASONIC SENSORS
            # ------------------------------------------------

            u1 = _topic_value(
                topics,
                "/sensor/ultrasonic_1"
            )

            u2 = _topic_value(
                topics,
                "/sensor/ultrasonic_2"
            )

            readings = [
                float(distance)
                for distance in (u1, u2)
                if _valid_number(distance)
                and 0 <= float(distance) < 999
            ]

            if readings:
                robot_data["distance"] = round(
                    min(readings),
                    1
                )

            # ------------------------------------------------
            # BATTERY
            # ------------------------------------------------

            status_text = _topic_value(
                topics,
                "/robot/status"
            )

            battery = _extract_battery(status_text)

            if battery is not None:
                robot_data["battery"] = round(
                    battery,
                    1
                )

            # ------------------------------------------------
            # FIRE DETECTION
            # ------------------------------------------------

            fire = _topic_value(
                topics,
                "/fire/detected"
            )

            if fire is not None:
                robot_data["fire"] = bool(fire)

            # ------------------------------------------------
            # FIRE CONFIDENCE
            # ------------------------------------------------

            confidence = _topic_value(
                topics,
                "/fire/confidence"
            )

            if _valid_number(confidence):

                # Convert 0.0-1.0 to percentage.
                robot_data["confidence"] = round(
                    float(confidence) * 100,
                    1
                )

            # ------------------------------------------------
            # ROBOT MODE
            # ------------------------------------------------

            mode = _topic_value(
                topics,
                "/robot/action"
            )

            if mode is not None:
                robot_data["mode"] = mode

            # ------------------------------------------------
            # CONNECTION STATUS
            # ------------------------------------------------

            robot_data["connected"] = True

            # ------------------------------------------------
            # SEND TELEMETRY TO DASHBOARD
            # ------------------------------------------------

            socketio.emit(
                "robot_update",
                robot_data.copy()
            )

            # Send the complete ROS snapshot separately.
            socketio.emit(
                "robot_snapshot",
                snapshot
            )

        except bridge_client.BridgeUnavailable as error:

            if robot_data["connected"]:

                app.logger.warning(
                    "Lost connection to ROS web bridge: %s",
                    error
                )

            robot_data["connected"] = False

            socketio.emit(
                "robot_update",
                robot_data.copy()
            )

        except Exception:

            robot_data["connected"] = False

            app.logger.exception(
                "Unexpected error while updating robot telemetry."
            )

            socketio.emit(
                "robot_update",
                robot_data.copy()
            )

        finally:
            # Avoid unnecessary database session retention if
            # another function in the task uses Flask-SQLAlchemy.
            with app.app_context():
                db.session.remove()

        socketio.sleep(1)


# ============================================================
# BACKGROUND TASK STARTUP
# ============================================================

_background_task_started = False
_background_task_lock = threading.Lock()


def start_background_tasks():
    """
    Start the telemetry loop once per application process.
    """

    global _background_task_started

    with _background_task_lock:

        if _background_task_started:
            return

        socketio.start_background_task(
            update_robot
        )

        _background_task_started = True

        app.logger.info(
            "FireScout background tasks initialized."
        )


# Start telemetry polling.
start_background_tasks()


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

if __name__ == "__main__":

    socketio.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
        use_reloader=False
    )
