from flask import Blueprint, render_template
from flask_login import login_required
from flask import request, jsonify

import bridge_client


dashboard_bp = Blueprint("dashboard", __name__)

# What the frontend is allowed to ask the robot to do. Keeps
# /robot/command from forwarding arbitrary strings straight into
# web_bridge's serial/motor commands.
DIRECTIONS = {"FORWARD", "BACKWARD", "LEFT", "RIGHT", "STOP"}


@dashboard_bp.route("/dashboard")
@login_required
def dashboard():

    # Placeholder shown only until the first "robot_update" socket
    # event arrives — kept the same shape as before so the existing
    # template doesn't need to change just for this.
    robot = {
        "battery": None,
        "temperature": None,
        "mode": "UNKNOWN",
        "fire": False,
        "confidence": 0,
        "distance": None
    }

    return render_template(
        "dashboard.html",
        robot=robot
    )


@dashboard_bp.route("/robot/command", methods=["POST"])
@login_required
def robot_command():

    data = request.get_json(silent=True) or {}

    command = str(data.get("command", "")).strip().upper()

    if command not in DIRECTIONS:
        return jsonify({
            "success": False,
            "error": f"Unknown command: {command!r}"
        }), 400

    try:
        bridge_client.send_move(command)
    except bridge_client.BridgeUnavailable as e:
        return jsonify({
            "success": False,
            "error": f"Robot unreachable: {e}"
        }), 502

    return jsonify({
        "success": True
    })

@dashboard_bp.route("/robot/mode", methods=["POST"])
@login_required
def robot_mode():
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode", "")).strip().upper()

    if mode not in {"AUTO", "MANUAL"}:
        return jsonify({
            "success": False,
            "error": "Mode must be AUTO or MANUAL"
        }), 400

    try:
        result = bridge_client.set_mode(mode)
    except bridge_client.BridgeUnavailable as e:
        return jsonify({
            "success": False,
            "error": f"Robot unreachable: {e}"
        }), 502

    return jsonify({
        "success": True,
        "mode": result.get("mode", mode),
        "bridge": result
    })

@dashboard_bp.route("/api/nodes")
@login_required
def nodes():
    try:
        return jsonify(bridge_client.get_nodes())
    except bridge_client.BridgeUnavailable as e:
        return jsonify({"error": str(e)}), 502


@dashboard_bp.route("/api/topics")
@login_required
def topics():
    try:
        return jsonify(bridge_client.get_topics())
    except bridge_client.BridgeUnavailable as e:
        return jsonify({"error": str(e)}), 502


@dashboard_bp.route("/api/history")
@login_required
def history():
    topic_names = request.args.getlist("topic")
    minutes = request.args.get("minutes", default=60, type=float)
    max_points = request.args.get("max_points", default=600, type=int)

    try:
        return jsonify(
            bridge_client.get_history(topic_names, minutes, max_points)
        )
    except bridge_client.BridgeUnavailable as e:
        return jsonify({"error": str(e)}), 502
