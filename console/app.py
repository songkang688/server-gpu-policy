#!/usr/bin/env python3
import json
import os
import pwd
import secrets
import subprocess
import urllib.error
import urllib.request
from datetime import timedelta

from flask import Flask, Response, jsonify, request, send_from_directory, session

ROOT = os.path.dirname(os.path.abspath(__file__))
CTL = ["/usr/bin/sudo", "-n", "/usr/local/sbin/gpu-console-ctl"]
SECRET_FILE = os.path.join(ROOT, ".secret")
H3_UPSTREAM = os.environ.get("H3_UPSTREAM", "").rstrip("/")

app = Flask(__name__, static_folder=os.path.join(ROOT, "static"), static_url_path="")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
if os.path.isfile(SECRET_FILE):
    with open(SECRET_FILE, "r") as f:
        app.secret_key = f.read().strip()
else:
    app.secret_key = secrets.token_hex(32)
    with open(SECRET_FILE, "w") as f:
        f.write(app.secret_key)
    os.chmod(SECRET_FILE, 0o600)


def local_ips():
    ips = {"127.0.0.1", "::1"}
    try:
        ips.update(subprocess.check_output(["hostname", "-I"], text=True).split())
    except (OSError, subprocess.CalledProcessError):
        pass
    return ips


def login_sessions():
    rows = []
    try:
        listing = subprocess.check_output(["loginctl", "--no-legend", "list-sessions"], text=True)
    except (OSError, subprocess.CalledProcessError):
        return rows
    for line in listing.splitlines():
        parts = line.split()
        if not parts:
            continue
        sid = parts[0]
        try:
            raw = subprocess.check_output(
                ["loginctl", "show-session", sid, "-p", "Name", "-p", "RemoteHost", "-p", "Service", "-p", "State"],
                text=True,
            )
        except (OSError, subprocess.CalledProcessError):
            continue
        info = {}
        for item in raw.splitlines():
            if "=" in item:
                k, v = item.split("=", 1)
                info[k] = v.strip()
        if info.get("State") not in ("active", "online"):
            continue
        name = info.get("Name") or ""
        if not name or name == "root":
            continue
        try:
            if pwd.getpwnam(name).pw_uid < 1000:
                continue
        except KeyError:
            continue
        rows.append({"name": name, "host": info.get("RemoteHost") or ""})
    return rows


def infer_user():
    peer = (request.remote_addr or "").split("%")[0]
    sess = login_sessions()
    if not sess:
        return None
    if peer in local_ips():
        names = sorted({s["name"] for s in sess})
        return names[0] if len(names) == 1 else None
    names = sorted({s["name"] for s in sess if s["host"] == peer})
    return names[0] if len(names) == 1 else None


def attach_user(user, actor=None, actor_admin=None):
    data, _ = ctl(["me", user])
    if not data.get("ok") and not data.get("name"):
        return None
    admin = bool(data.get("is_console_admin"))
    session.permanent = True
    session["user"] = user
    session["is_console_admin"] = admin
    session["role"] = "管理员" if admin else "普通用户"
    if actor:
        session["actor"] = actor
    elif admin:
        session["actor"] = user
    if actor_admin is None:
        actor_admin = admin if not actor or actor == user else bool(session.get("actor_is_admin"))
    session["actor_is_admin"] = bool(actor_admin)
    session.pop("skip_auto", None)
    data["is_console_admin"] = admin
    data["role"] = session["role"]
    return data


def actor_name():
    return session.get("actor") or session.get("user")


def can_switch():
    return bool(session.get("actor_is_admin"))


def require_switcher():
    u, err = require_login()
    if err:
        return None, err
    if not can_switch():
        return None, (jsonify({"ok": False, "error": "需要管理员账号"}), 403)
    return u, None


def auto_login():
    if session.get("skip_auto"):
        return None
    if session.get("user"):
        return session["user"]
    user = infer_user()
    if not user:
        return None
    return attach_user(user) and user


def ctl(args, stdin=None):
    p = subprocess.run(
        CTL + args,
        input=stdin,
        capture_output=True,
        text=True,
    )
    raw = (p.stdout or "").strip() or (p.stderr or "").strip()
    try:
        data = json.loads(raw) if raw else {"ok": False, "error": "空返回"}
    except json.JSONDecodeError:
        data = {"ok": False, "error": raw or "ctl 解析失败"}
    return data, p.returncode


def current():
    return session.get("user")


def require_login():
    auto_login()
    u = current()
    if not u:
        return None, (jsonify({"ok": False, "error": "未登录"}), 401)
    return u, None


def require_admin():
    u, err = require_login()
    if err:
        return None, err
    if not session.get("is_console_admin"):
        return None, (jsonify({"ok": False, "error": "需要管理员账号"}), 403)
    return u, None


@app.route("/")
def index():
    resp = send_from_directory(app.static_folder, "index.html")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


@app.route("/health")
def health():
    return "ok\n", 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.route("/h3", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@app.route("/h3/", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def h3_root():
    return h3_proxy("")


@app.route("/h3/<path:sub>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def h3_proxy(sub):
    if not H3_UPSTREAM:
        return Response("未启用", status=404, content_type="text/plain; charset=utf-8")
    url = H3_UPSTREAM + "/" + sub
    if request.query_string:
        url += "?" + request.query_string.decode("utf-8", "replace")
    headers = {}
    for key, value in request.headers:
        if key.lower() in ("host", "content-length", "transfer-encoding", "connection"):
            continue
        headers[key] = value
    body = None if request.method in ("GET", "HEAD") else request.get_data()
    upstream_req = urllib.request.Request(url, data=body, headers=headers, method=request.method)
    try:
        upstream = urllib.request.urlopen(upstream_req, timeout=180)
    except urllib.error.HTTPError as exc:
        return Response(
            exc.read(),
            status=exc.code,
            content_type=exc.headers.get("Content-Type", "text/plain; charset=utf-8"),
        )
    except Exception:
        return Response("H3 未就绪", status=502, content_type="text/plain; charset=utf-8")

    def chunks():
        try:
            while True:
                data = upstream.read(65536)
                if not data:
                    break
                yield data
        finally:
            upstream.close()

    resp = Response(chunks(), status=upstream.status, content_type=upstream.headers.get("Content-Type"))
    disp = upstream.headers.get("Content-Disposition")
    if disp:
        resp.headers["Content-Disposition"] = disp
    return resp


@app.route("/api/login", methods=["POST"])
def login():
    body = request.get_json(force=True, silent=True) or {}
    user = (body.get("username") or "").strip()
    password = body.get("password") or ""
    data, _ = ctl(["auth", user], stdin=password)
    if not data.get("ok"):
        return jsonify({"ok": False, "error": data.get("error") or "登录失败"}), 401
    attach_user(user, actor=user)
    return jsonify(data)


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    session["skip_auto"] = True
    return jsonify({"ok": True})


@app.route("/api/me")
def me():
    u, err = require_login()
    if err:
        return err
    data, _ = ctl(["me", u])
    admin = bool(data.get("is_console_admin")) or bool(session.get("is_console_admin"))
    data["is_console_admin"] = admin
    data["role"] = "管理员" if admin else "普通用户"
    data.pop("password", None)
    actor = actor_name()
    data["actor"] = actor
    data["impersonated"] = bool(actor and actor != u)
    data["can_switch"] = can_switch()
    return jsonify(data)


@app.route("/api/switch-targets")
def switch_targets():
    _, err = require_switcher()
    if err:
        return err
    data, _ = ctl(["list"])
    names = [u.get("name") for u in (data.get("users") or []) if u.get("name")]
    return jsonify({"ok": True, "users": names, "actor": actor_name()})


@app.route("/api/switch", methods=["POST"])
def switch_account():
    _, err = require_switcher()
    if err:
        return err
    body = request.get_json(force=True, silent=True) or {}
    target = (body.get("username") or "").strip()
    data, _ = ctl(["me", target])
    if not data.get("ok") and not data.get("name"):
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    actor = actor_name()
    attach_user(target, actor=actor, actor_admin=True)
    data["ok"] = True
    data["actor"] = actor
    data["impersonated"] = target != actor
    data["can_switch"] = True
    data.pop("password", None)
    return jsonify(data)


@app.route("/api/users")
def users():
    _, err = require_admin()
    if err:
        return err
    data, _ = ctl(["list"])
    return jsonify(data)


@app.route("/api/users", methods=["POST"])
def users_create():
    _, err = require_admin()
    if err:
        return err
    data, _ = ctl(["create"], stdin=json.dumps(request.get_json(force=True) or {}))
    return jsonify(data), (200 if data.get("ok") else 400)


@app.route("/api/users/<name>", methods=["PATCH"])
def users_update(name):
    _, err = require_admin()
    if err:
        return err
    body = request.get_json(force=True) or {}
    body["name"] = name
    data, _ = ctl(["update"], stdin=json.dumps(body))
    return jsonify(data), (200 if data.get("ok") else 400)


@app.route("/api/users/<name>", methods=["DELETE"])
def users_delete(name):
    _, err = require_admin()
    if err:
        return err
    data, _ = ctl(["delete", name])
    return jsonify(data), (200 if data.get("ok") else 400)


@app.route("/api/users/<name>/detail")
def users_detail(name):
    _, err = require_admin()
    if err:
        return err
    data, _ = ctl(["detail", name])
    data.pop("password", None) if data.get("password_hidden") else None
    return jsonify(data), (200 if data.get("ok") else 400)


@app.route("/api/gpus")
def gpus():
    u, err = require_login()
    if err:
        return err
    data, _ = ctl(["gpus"])
    me_data, _ = ctl(["me", u])
    allowed = me_data.get("gpus") or ""
    if session.get("is_console_admin"):
        data["allowed"] = [int(g["id"]) for g in (data.get("gpus") or []) if isinstance(g, dict) and str(g.get("id", "")).isdigit()]
    else:
        data["allowed"] = [int(x) for x in allowed.split(",") if x.strip().isdigit()] if allowed else []
    data["viewer"] = u
    data["is_console_admin"] = bool(session.get("is_console_admin"))
    return jsonify(data)


if __name__ == "__main__":
    import threading

    from werkzeug.serving import make_server

    ports = [int(x) for x in os.environ.get("GPU_CONSOLE_PORTS", "8787,8080").split(",") if x.strip()]
    for port in ports:
        srv = make_server("0.0.0.0", port, app, threaded=True)
        threading.Thread(target=srv.serve_forever, name=f"http-{port}", daemon=True).start()
        print(f"listening 0.0.0.0:{port}", flush=True)
    threading.Event().wait()
