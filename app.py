from flask import Flask, render_template
from flask_login import LoginManager
from flask_socketio import SocketIO

from config import Config
from database import db
from models import User

import random


app = Flask(__name__)

app.config.from_object(Config)

db.init_app(app)

socketio = SocketIO(app)

login_manager = LoginManager()

login_manager.login_view = "auth.login"

login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


from routes.auth import auth_bp
from routes.dashboard import dashboard_bp

app.register_blueprint(auth_bp)

app.register_blueprint(dashboard_bp)

with app.app_context():
    db.create_all()


robot_data = {
    "battery": 95,
    "temperature": 31,
    "distance": 120,
    "mode": "AUTO",
    "fire": False,
    "confidence": 0
}


def update_robot():
    """
    Background loop that simulates live telemetry for the dashboard.
    Swap this out for real sensor/camera readings once the robot's
    serial telemetry and YOLO fire-detection are wired in.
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

        # Placeholder fire-detection simulation — replace with real
        # YOLO/camera inference results.
        if random.random() < 0.05:
            robot_data["fire"] = not robot_data["fire"]
            robot_data["confidence"] = round(
                random.uniform(55, 98), 1
            ) if robot_data["fire"] else 0

        socketio.emit(
            "robot_update",
            robot_data
        )

        # socketio.sleep() (not time.sleep()) — this yields control back
        # to eventlet's event loop instead of blocking the whole process
        # for a second at a time, which was freezing every request.
        socketio.sleep(1)


# NOTE: this used to sit after the "if __name__" block below, past the
# blocking socketio.run() call — which meant it never actually ran and
# the dashboard's live battery/temperature/etc. never updated. It also
# used to start a plain threading.Thread, which doesn't reliably talk
# to eventlet's event loop — emits from it silently never reached
# connected clients. socketio.start_background_task() is the
# Flask-SocketIO-recommended way to run this loop correctly under
# whichever async mode (eventlet here) is active.
socketio.start_background_task(update_robot)


if __name__ == "__main__":
    # use_reloader=False keeps the telemetry thread from being started
    # twice (Flask's auto-reloader re-runs this whole file in a
    # subprocess when it's on).
    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=True,
        use_reloader=False
    )
