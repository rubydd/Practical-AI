"""Single-operator access gate for a restricted pilot, not an SSO/RBAC system."""
import hmac
import ipaddress
import os
from urllib.parse import urlsplit

from flask import jsonify, request


def _loopback_request():
    try:
        hostname = urlsplit(request.host_url).hostname
        return (hostname in ("localhost", "127.0.0.1", "::1")
                and ipaddress.ip_address(request.remote_addr or "").is_loopback)
    except ValueError:
        return False


def install_access_gate(app):
    username = os.environ.get("ATTENDANCE_PILOT_USERNAME", "")
    password = os.environ.get("ATTENDANCE_PILOT_PASSWORD", "")
    public_origin = os.environ.get("ATTENDANCE_PUBLIC_ORIGIN", "").rstrip("/")
    hosted = bool(os.environ.get("RENDER") or os.environ.get("ATTENDANCE_HOSTED") == "1")
    # If any pilot configuration is supplied, require a complete configuration.
    configured = bool(username or password or public_origin)
    valid_credentials = bool(username and len(password) >= 16 and ":" not in username)
    try:
        parsed = urlsplit(public_origin)
        valid_origin = (not public_origin or
                        (parsed.scheme == "https" and bool(parsed.hostname) and
                         not parsed.username and not parsed.password and
                         not parsed.path and not parsed.query and not parsed.fragment))
        if public_origin:
            parsed.port  # Validate the port if explicitly supplied.
    except ValueError:
        valid_origin = False

    @app.before_request
    def enforce_access():
        local = _loopback_request()
        if not (hosted or configured or not local):
            return None
        if not valid_credentials or not valid_origin or ((hosted or not local) and not public_origin):
            return jsonify(error="Restricted pilot access is not configured. Contact the system administrator."), 503
        auth = request.authorization
        if (auth is None or auth.type.lower() != "basic"
                or not hmac.compare_digest((auth.username or "").encode(), username.encode())
                or not hmac.compare_digest((auth.password or "").encode(), password.encode())):
            return (jsonify(error="Authorized staff sign-in required."), 401,
                    {"WWW-Authenticate": 'Basic realm="Attendance OS restricted pilot", charset="UTF-8"'})
        # Origin is pinned to trusted deployment configuration, never to
        # untrusted X-Forwarded-* headers. External HTTPS must be enforced by
        # the hosting proxy.
        if request.method in ("POST", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin != (public_origin or request.host_url.rstrip("/")):
                return jsonify(error="Cross-origin requests are not allowed."), 403
        return None

    @app.after_request
    def private_responses(response):
        if request.endpoint != "static" or response.status_code >= 400:
            response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    return public_origin if valid_origin else ""
