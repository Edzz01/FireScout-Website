"""HTTP client for the FireScout ROS web bridge (web_bridge.py).

Talking to the bridge over plain HTTP, instead of importing rclpy directly
into this process, keeps ROS's event loop out of eventlet's way entirely -
this only ever does ordinary socket calls, which eventlet's monkey-patched
`socket`/`ssl` handle cooperatively as long as eventlet.monkey_patch() ran
before anything else was imported (see the top of app.py).

Functions used by the website:
    get_status, get_snapshot, get_nodes, get_topics, get_history,
    get_mode, set_mode, send_move
"""

import os

import requests

BRIDGE_URL = os.environ.get("WEB_BRIDGE_URL", "http://127.0.0.1:5001").rstrip("/")
BRIDGE_TOKEN = os.environ.get("WEB_BRIDGE_TOKEN", "").strip()
REQUEST_TIMEOUT = 3.0

# Drive commands are re-sent ~7 times a second while a button is held, so a
# slow request must give up quickly instead of piling up behind the next one.
MOVE_TIMEOUT = 1.5

VALID_MODES = ("AUTO", "MANUAL")

# One shared session keeps the TCP connection to the bridge open between
# requests. Without it, every press-and-hold tick would open a brand-new
# connection to the Pi, which adds noticeable lag over the internet/Tailscale.
_session = requests.Session()


class BridgeUnavailable(Exception):
    """The bridge can't be reached, timed out, or hit an internal error."""


class BridgeRejected(BridgeUnavailable):
    """The bridge answered but refused the request (HTTP 4xx), e.g. 409 when
    the robot is in AUTO mode, 400 for a bad value, or 401 when the token is
    wrong.

    It subclasses BridgeUnavailable on purpose: any route that only catches
    BridgeUnavailable still handles a refusal (as an error response) instead
    of crashing with HTTP 500. Routes that want the details can catch
    BridgeRejected first and read .status and .message.
    """

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def _error_message(response):
    try:
        data = response.json()
        if isinstance(data, dict) and data.get("error"):
            return str(data["error"])
    except ValueError:
        pass
    return response.text[:200] or f"HTTP {response.status_code}"


def _get(path, params=None):
    try:
        r = _session.get(f"{BRIDGE_URL}{path}", params=params, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        raise BridgeUnavailable(str(e)) from e


def _post(path, payload, timeout):
    """POST a command. The bridge requires the token on every POST when
    FIRESCOUT_MOVE_TOKEN is set on the Pi, so it is always sent here."""
    headers = {}
    if BRIDGE_TOKEN:
        headers["X-FireScout-Token"] = BRIDGE_TOKEN

    try:
        r = _session.post(
            f"{BRIDGE_URL}{path}",
            json=payload,
            headers=headers,
            timeout=timeout,
        )
    except requests.RequestException as e:
        raise BridgeUnavailable(str(e)) from e

    if 400 <= r.status_code < 500:
        raise BridgeRejected(r.status_code, _error_message(r))

    if r.status_code >= 500:
        raise BridgeUnavailable(f"bridge answered HTTP {r.status_code}")

    return r.json()


def get_status():
    return _get("/api/status")


def get_snapshot():
    return _get("/api/snapshot")


def get_nodes():
    return _get("/api/nodes")


def get_topics():
    return _get("/api/topics")


def get_history(topics=None, minutes=60, max_points=600):
    params = {"minutes": minutes, "max_points": max_points}
    if topics:
        # requests repeats a list value as repeated query params, matching
        # web_bridge's request.args.getlist('topic').
        params["topic"] = list(topics)
    return _get("/api/history", params=params)


def get_mode():
    """Current mode on the robot: {"mode": "AUTO" | "MANUAL"}."""
    return _get("/api/mode")


def set_mode(mode):
    """Switch the robot between AUTO and MANUAL.

    Returns the bridge's reply, e.g. {"status": "success", "mode": "AUTO"}.
    """
    mode = str(mode).strip().upper()

    if mode not in VALID_MODES:
        raise BridgeRejected(400, f"mode must be one of {VALID_MODES}")

    return _post("/api/mode", {"mode": mode}, REQUEST_TIMEOUT)


def send_move(direction):
    return _post("/api/move", {"direction": direction}, MOVE_TIMEOUT)
