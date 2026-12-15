import os

import requests

from flask import (
    Blueprint,
    render_template,
    request,
    jsonify,
    Response,
    stream_with_context
)

from flask_login import login_required

import bridge_client


dashboard_bp = Blueprint("dashboard", __name__)


# What the frontend is allowed to ask the robot to do.
# Keeps /robot/command from forwarding arbitrary strings
# straight into web_bridge's serial/motor commands.

DIRECTIONS = {"FORWARD", "BACKWARD", "LEFT", "RIGHT", "STOP"}


# ============================================================
# DASHBOARD
# ============================================================

@dashboard_bp.route("/dashboard")
@login_required
def dashboard():

    # Placeholder shown only until the first robot_update
    # socket event arrives.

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


# ============================================================
# CAMERA STREAM
# ============================================================

@dashboard_bp.route("/camera/stream")
@login_required
def camera_stream():

    """
    Securely proxy the Raspberry Pi MJPEG camera stream.

    The browser accesses:
        /camera/stream

    Render connects to:
        CAMERA_STREAM_URL

    Authentication:
        X-Camera-Token

    The camera token is never exposed to the browser.
    """

    camera_url = os.environ.get(
        "CAMERA_STREAM_URL",
        ""
    ).strip()

    camera_token = os.environ.get(
        "CAMERA_STREAM_TOKEN",
        ""
    ).strip()

    # Check whether camera configuration exists.

    if not camera_url or not camera_token:

        return jsonify({
            "error": "Camera streaming is not configured."
        }), 503

    # Connect to the Raspberry Pi camera server.

    try:

        upstream = requests.get(
            camera_url,
            headers={
                "X-Camera-Token": camera_token
            },
            stream=True,
            timeout=(5, None)
        )

    except requests.RequestException:

        return jsonify({
            "error": "Unable to connect to the Raspberry Pi camera."
        }), 502

    # Make sure the Raspberry Pi accepted authentication.

    if upstream.status_code != 200:

        upstream.close()

        return jsonify({
            "error": "The Raspberry Pi camera rejected the stream request."
        }), 502

    # Preserve the multipart MJPEG content type.

    content_type = upstream.headers.get(
        "Content-Type",
        "multipart/x-mixed-replace; boundary=frame"
    )

    # Forward the camera frames to the browser.

    @stream_with_context
    def generate():

        try:

            for chunk in upstream.iter_content(
                chunk_size=8192
            ):

                if chunk:
                    yield chunk

        finally:

            upstream.close()

    return Response(
        generate(),
        content_type=content_type,
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no"
        }
    )


# ============================================================
# CNN (YOLO) SERVICE - SEPARATE FROM THE CAMERA SERVER
# ============================================================
# Uses its own env vars so the existing CAMERA_STREAM_* values
# for the Raspberry Pi camera server are never touched:
#
#   CNN_STREAM_URL    https://<tailscale-host>/cnn/stream
#   CNN_STATUS_URL    https://<tailscale-host>/cnn/status
#   CNN_STREAM_TOKEN  must match CNN_STREAM_TOKEN on the Pi
#
# The token is sent in X-Camera-Token (same as the camera proxy)
# and also as Authorization: Bearer, so it works with either
# header style in cnn_server.py.


def _cnn_config():

    return (
        os.environ.get("CNN_STREAM_URL", "").strip(),
        os.environ.get("CNN_STATUS_URL", "").strip(),
        os.environ.get("CNN_STREAM_TOKEN", "").strip()
    )


def _cnn_headers(token):

    return {
        "X-Camera-Token": token,
        "Authorization": f"Bearer {token}"
    }


@dashboard_bp.route("/cnn/stream")
@login_required
def cnn_stream():

    """Proxy the annotated YOLO MJPEG stream from the Pi."""

    stream_url, _, token = _cnn_config()

    if not stream_url or not token:

        return jsonify({
            "error": "CNN streaming is not configured."
        }), 503

    try:

        upstream = requests.get(
            stream_url,
            headers=_cnn_headers(token),
            stream=True,
            timeout=(5, None)
        )

    except requests.RequestException:

        return jsonify({
            "error": "Unable to connect to the CNN service."
        }), 502

    if upstream.status_code != 200:

        upstream.close()

        return jsonify({
            "error": "The CNN service rejected the stream request."
        }), 502

    content_type = upstream.headers.get(
        "Content-Type",
        "multipart/x-mixed-replace; boundary=frame"
    )

    @stream_with_context
    def generate():

        try:

            for chunk in upstream.iter_content(chunk_size=8192):

                if chunk:
                    yield chunk

        finally:

            upstream.close()

    return Response(
        generate(),
        content_type=content_type,
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no"
        }
    )


@dashboard_bp.route("/cnn/status")
@login_required
def cnn_status():

    """Proxy the CNN detection status (fire / smoke / confidence)."""

    _, status_url, token = _cnn_config()

    if not status_url or not token:

        return jsonify({
            "connected": False,
            "error": "CNN status is not configured."
        }), 503

    try:

        r = requests.get(
            status_url,
            headers=_cnn_headers(token),
            timeout=3
        )

        if r.status_code != 200:

            return jsonify({
                "connected": False,
                "error": f"CNN service returned {r.status_code}."
            }), 502

        return jsonify(r.json())

    except (requests.RequestException, ValueError):

        return jsonify({
            "connected": False,
            "error": "Unable to reach the CNN service."
        }), 502


# ============================================================
# ROBOT MOVEMENT COMMAND
# ============================================================

@dashboard_bp.route("/robot/command", methods=["POST"])
@login_required
def robot_command():

    data = request.get_json(silent=True) or {}

    command = str(
        data.get("command", "")
    ).strip().upper()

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


# ============================================================
# ROBOT MODE
# ============================================================

@dashboard_bp.route("/robot/mode", methods=["POST"])
@login_required
def robot_mode():

    data = request.get_json(silent=True) or {}

    mode = str(
        data.get("mode", "")
    ).strip().upper()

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


# ============================================================
# ROS NODES
# ============================================================

@dashboard_bp.route("/api/nodes")
@login_required
def nodes():

    try:

        return jsonify(
            bridge_client.get_nodes()
        )

    except bridge_client.BridgeUnavailable as e:

        return jsonify({
            "error": str(e)
        }), 502


# ============================================================
# ROS TOPICS
# ============================================================

@dashboard_bp.route("/api/topics")
@login_required
def topics():

    try:

        return jsonify(
            bridge_client.get_topics()
        )

    except bridge_client.BridgeUnavailable as e:

        return jsonify({
            "error": str(e)
        }), 502


# ============================================================
# ROS HISTORY
# ============================================================

@dashboard_bp.route("/api/history")
@login_required
def history():

    topic_names = request.args.getlist("topic")

    minutes = request.args.get(
        "minutes",
        default=60,
        type=float
    )

    max_points = request.args.get(
        "max_points",
        default=600,
        type=int
    )

    try:

        return jsonify(
            bridge_client.get_history(
                topic_names,
                minutes,
                max_points
            )
        )

    except bridge_client.BridgeUnavailable as e:

        return jsonify({
            "error": str(e)
        }), 502
