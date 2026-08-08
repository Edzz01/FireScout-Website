from flask import Blueprint, render_template
from flask_login import login_required
from flask import request, jsonify


dashboard_bp = Blueprint("dashboard", __name__)

@dashboard_bp.route("/dashboard")
@login_required
def dashboard():

    robot = {
        "battery": 94,
        "temperature": 32.8,
        "mode": "AUTO",
        "fire": False,
        "confidence": 0,
        "distance": 125
    }

    return render_template(
        "dashboard.html",
        robot=robot
    )

@dashboard_bp.route("/robot/command", methods=["POST"])
@login_required
def robot_command():

    data = request.get_json()

    command = data.get("command")

    print(f"Robot Command: {command}")

    return jsonify({
        "success": True
    })
