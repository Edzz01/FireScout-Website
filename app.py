
import os
import re
import threading
import time
import hmac
import math

from flask import Flask, render_template, request, jsonify
from flask_login import LoginManager, current_user, login_required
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
    Existing usernames are not overwritten.
    """

    created = 0

    entries = os.environ.get("SEED_USERS", "").split(",")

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
# EXISTING ROS ROBOT TELEMETRY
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

_MAX_TOPIC_AGE = 5.0


# ============================================================
# NEW INDEPENDENT ARDUINO SENSOR TELEMETRY
# ============================================================

sensor_data = {
    "device_id": "FIRESCOUT-01",
    "temperature": None,
    "gas": None,
    "ultrasonic_1": None,
    "ultrasonic_2": None,
    "connected": False,
    "last_update": None
}

sensor_data_lock = threading.Lock()

SENSOR_MAX_AGE = 5.0


def valid_sensor_number(value):
    """
    Accept finite JSON numbers, but reject booleans,
    strings, NaN, and infinity.
    """

    if isinstance(value, bool):
        return False

    if not isinstance(value, (int, float)):
        return False

    return math.isfinite(float(value))


def get_sensor_snapshot():
    """
    Return a safe copy of the latest sensor data.

    The sensor is considered connected if the Pi has
    submitted telemetry within the last five seconds.
    """

    with sensor_data_lock:
        result = sensor_data.copy()

    last_update = result["last_update"]

    if last_update is not None:
        result["connected"] = (
            time.time() - last_update <= SENSOR_MAX_AGE
        )
    else:
        result["connected"] = False

    return result


# ============================================================
# SENSOR INGEST API
# ============================================================

@app.route("/api/telemetry", methods=["POST"])
def receive_sensor_telemetry():
    """
    Receive sensor readings from the standalone
    Raspberry Pi Arduino bridge.

    Authentication:
        X-Sensor-Token: SENSOR_INGEST_TOKEN

    Expected JSON:
        {
            "device_id": "FIRESCOUT-01",
            "temperature": 32.5,
            "gas": 420,
            "ultrasonic_1": 45.2,
            "ultrasonic_2": 68.4
        }
    """

    configured_token = os.environ.get(
        "SENSOR_INGEST_TOKEN",
        ""
    )

    # Fail closed if Render has no token configured.
    if not configured_token:
        app.logger.error(
            "SENSOR_INGEST_TOKEN is not configured."
        )
        return jsonify({
            "success": False,
            "error": "Sensor ingestion is not configured."
        }), 503

    supplied_token = request.headers.get(
        "X-Sensor-Token",
        ""
    )

    if not hmac.compare_digest(
        supplied_token,
        configured_token
    ):
        return jsonify({
            "success": False,
            "error": "Unauthorized."
        }), 401

    payload = request.get_json(silent=True)

    if not isinstance(payload, dict):
        return jsonify({
            "success": False,
            "error": "A valid JSON object is required."
        }), 400

    required_fields = [
        "temperature",
        "gas",
        "ultrasonic_1",
        "ultrasonic_2"
    ]

    for field in required_fields:
        if field not in payload:
            return jsonify({
                "success": False,
                "error": "Missing field: " + field
            }), 400

        if not valid_sensor_number(payload[field]):
            return jsonify({
                "success": False,
                "error": "Invalid numeric field: " + field
            }), 400

    temperature = float(payload["temperature"])
    gas = float(payload["gas"])
    ultrasonic_1 = float(payload["ultrasonic_1"])
    ultrasonic_2 = float(payload["ultrasonic_2"])

    # --------------------------------------------------------
    # SENSOR RANGE VALIDATION
    # --------------------------------------------------------

    if not -100 <= temperature <= 500:
        return jsonify({
            "success": False,
            "error": "Temperature is outside the accepted range."
        }), 400

    if not 0 <= gas <= 1023:
        return jsonify({
            "success": False,
            "error": "Gas reading must be between 0 and 1023."
        }), 400

    if not 0 <= ultrasonic_1 <= 999:
        return jsonify({
            "success": False,
            "error": "Ultrasonic 1 reading is invalid."
        }), 400

    if not 0 <= ultrasonic_2 <= 999:
        return jsonify({
            "success": False,
            "error": "Ultrasonic 2 reading is invalid."
        }), 400

    device_id = payload.get(
        "device_id",
        "FIRESCOUT-01"
    )

    if not isinstance(device_id, str) or not device_id.strip():
        return jsonify({
            "success": False,
            "error": "Invalid device_id."
        }), 400

    now = time.time()

    # --------------------------------------------------------
    # UPDATE LATEST SENSOR VALUES
    # --------------------------------------------------------

    with sensor_data_lock:
        sensor_data.update({
            "device_id": device_id.strip(),
            "temperature": round(temperature, 2),
            "gas": int(round(gas)),
            "ultrasonic_1": round(ultrasonic_1, 2),
            "ultrasonic_2": round(ultrasonic_2, 2),
            "connected": True,
            "last_update": now
        })

        outgoing_data = sensor_data.copy()

    # --------------------------------------------------------
    # BROADCAST TO DASHBOARD
    # --------------------------------------------------------

    outgoing_data["connected"] = True

    socketio.emit(
        "sensor_update",
        outgoing_data
    )

    return jsonify({
        "success": True,
        "message": "Sensor telemetry received.",
        "device_id": device_id.strip()
    }), 200


# ============================================================
# SENSOR DATA API FOR DASHBOARD INITIAL LOAD
# ============================================================

@app.route("/api/sensor-telemetry", methods=["GET"])
@login_required
def get_sensor_telemetry():
    """
    Return the latest sensor readings to authenticated
    dashboard users.
    """

    return jsonify(get_sensor_snapshot()), 200


# ============================================================
# EXISTING ROS TELEMETRY HELPERS
# ============================================================

def _topic_value(topics_by_name, name):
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
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
    )


# ============================================================
# EXISTING ROS ROBOT TELEMETRY BACKGROUND TASK
# ============================================================

def update_robot():
    """
    Existing ROS telemetry polling.
    This remains independent of the new Arduino sensor API.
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

            # TEMPERATURE
            temperature = _topic_value(
                topics,
                "/sensor/temperature"
            )

            if _valid_number(temperature):
                robot_data["temperature"] = round(
                    float(temperature),
                    1
                )

            # ULTRASONIC SENSORS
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

            # BATTERY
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

            # FIRE DETECTION
            fire = _topic_value(
                topics,
                "/fire/detected"
            )

            if fire is not None:
                robot_data["fire"] = bool(fire)

            # FIRE CONFIDENCE
            confidence = _topic_value(
                topics,
                "/fire/confidence"
            )

            if _valid_number(confidence):
                robot_data["confidence"] = round(
                    float(confidence) * 100,
                    1
                )

            # ROBOT MODE
            mode = _topic_value(
                topics,
                "/robot/action"
            )

            if mode is not None:
                robot_data["mode"] = mode

            # ROS CONNECTION
            robot_data["connected"] = True

            socketio.emit(
                "robot_update",
                robot_data.copy()
            )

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
            with app.app_context():
                db.session.remove()

        socketio.sleep(1)


# ============================================================
# BACKGROUND TASK STARTUP
# ============================================================

_background_task_started = False
_background_task_lock = threading.Lock()


def start_background_tasks():
    global _background_task_started

    with _background_task_lock:
        if _background_task_started:
            return

        socketio.start_background_task(update_robot)

        _background_task_started = True

        app.logger.info(
            "FireScout background tasks initialized."
        )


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
