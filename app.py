
from flask import Flask, render_template
from flask_login import LoginManager
from flask_socketio import SocketIO

from config import Config
from database import db
from models import User

import random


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


# ============================================================
# USER AUTHENTICATION
# ============================================================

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


# ============================================================
# DATABASE INITIALIZATION
# ============================================================

with app.app_context():
    db.create_all()


# ============================================================
# ROBOT TELEMETRY DATA
# ============================================================

robot_data = {
    "battery": 95,
    "temperature": 31,
    "distance": 120,
    "mode": "AUTO",
    "fire": False,
    "confidence": 0
}


# ============================================================
# SIMULATED ROBOT TELEMETRY
# ============================================================

def update_robot():
    """
    Temporary simulated telemetry for the dashboard.

    Replace this simulation with actual robot data from the
    Raspberry Pi ROS 2 web bridge when the secure connection
    between Render and the Raspberry Pi is configured.
    """

    while True:

        robot_data["battery"] = max(
            0,
            robot_data["battery"] - 0.02
        )

        robot_data["temperature"] = round(
            random.uniform(28, 45),
            1
        )

        robot_data["distance"] = random.randint(
            40,
            250
        )

        # Simulated fire detection.
        if random.random() < 0.05:

            robot_data["fire"] = not robot_data["fire"]

            robot_data["confidence"] = (
                round(random.uniform(55, 98), 1)
                if robot_data["fire"]
                else 0
            )

        # Send telemetry to connected dashboard clients.
        socketio.emit(
            "robot_update",
            robot_data.copy()
        )

        # Yield control without blocking the server.
        socketio.sleep(1)


# ============================================================
# BACKGROUND TASK STARTUP
# ============================================================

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

if __name__ == "__main__":

    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=False,
        use_reloader=False
    )
