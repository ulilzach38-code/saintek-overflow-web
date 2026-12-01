"""
HTTP Server entry point for Saintek Overflow.
Uses Python standard library ThreadingHTTPServer + sqlite3 (zero external dependencies).
"""

import json
import mimetypes
import os
import re
import traceback
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from controllers import AdminController, AuthController, QuestionController, SearchController
from database import DBError, DB_PATH, init_db, is_postgres_configured
from services import ServiceError, ValidationError

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
COOKIE_NAME = "saintek_session"


def create_handler(db_path: str = DB_PATH):
    auth_ctrl = AuthController(db_path)
    search_ctrl = SearchController(db_path)
    question_ctrl = QuestionController(db_path)
    admin_ctrl = AdminController(db_path)

    class SaintekRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:
            # Concise server logging
            print(f"[{self.log_date_time_string()}] {format % args}")

        def _send_json(self, status_code: int, payload: object, extra_headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValidationError("Format JSON tidak valid.", 400) from exc

        def _extract_token(self) -> str | None:
            auth_header = self.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                return auth_header[7:].strip()
            raw_cookie = self.headers.get("Cookie", "")
            if raw_cookie:
                c = cookies.SimpleCookie()
                c.load(raw_cookie)
                if COOKIE_NAME in c:
                    return c[COOKIE_NAME].value
            return None

        def _require_user(self) -> dict:
            user = auth_ctrl.current_user(self._extract_token())
            if not user:
                raise ValidationError("Silakan login terlebih dahulu untuk mengakses fitur ini.", 401)
            return user

        def _serve_static(self, rel_path: str) -> None:
            clean = os.path.normpath(rel_path.lstrip("/"))
            if clean in ("", "."):
                clean = "index.html"
            full_path = os.path.abspath(os.path.join(STATIC_DIR, clean))
            if not full_path.startswith(os.path.abspath(STATIC_DIR)) or not os.path.isfile(full_path):
                # Fallback to SPA index.html for unknown frontend routes
                full_path = os.path.join(STATIC_DIR, "index.html")

            mime_type, _ = mimetypes.guess_type(full_path)
            if full_path.endswith(".js"):
                mime_type = "application/javascript; charset=utf-8"
            elif full_path.endswith(".css"):
                mime_type = "text/css; charset=utf-8"
            elif full_path.endswith(".html"):
                mime_type = "text/html; charset=utf-8"
            elif not mime_type:
                mime_type = "application/octet-stream"

            with open(full_path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle_error(self, exc: Exception) -> None:
            if isinstance(exc, ValidationError):
                self._send_json(exc.status_code, {"error": exc.message})
            elif isinstance(exc, ServiceError):
                self._send_json(exc.status_code, {"error": exc.message})
            elif isinstance(exc, DBError):
                traceback.print_exc()
                self._send_json(503, {"error": "Koneksi database sedang sibuk/terputus. Silakan coba lagi."})
            else:
                traceback.print_exc()
                self._send_json(500, {"error": "Terjadi kesalahan internal pada server."})

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            try:
                if path == "/api/health":
                    db_mode = "supabase-postgres" if is_postgres_configured(db_path) else "sqlite-local"
                    self._send_json(200, {"status": "ok", "app": "Saintek Overflow", "database": db_mode})
                    return

                if path == "/api/bootstrap":
                    user = auth_ctrl.current_user(self._extract_token())
                    notifications = auth_ctrl.notifications(user) if user else []
                    categories = question_ctrl.categories()
                    stats = question_ctrl.stats()
                    questions = search_ctrl.request_search(query)
                    self._send_json(
                        200,
                        {
                            "user": user,
                            "notifications": notifications,
                            "categories": categories,
                            "stats": stats,
                            "questions": questions,
                        },
                    )
                    return

                if path == "/api/auth/me":
                    user = auth_ctrl.current_user(self._extract_token())
                    self._send_json(200, {"user": user})
                    return

                if path == "/api/notifications":
                    user = self._require_user()
                    self._send_json(200, {"items": auth_ctrl.notifications(user)})
                    return

                if path == "/api/categories":
                    self._send_json(200, {"items": question_ctrl.categories()})
                    return

                if path == "/api/stats":
                    self._send_json(200, question_ctrl.stats())
                    return

                if path == "/api/questions":
                    result = search_ctrl.request_search(query)
                    self._send_json(200, result)
                    return

                m_q = re.fullmatch(r"/api/questions/(\d+)", path)
                if m_q:
                    user = auth_ctrl.current_user(self._extract_token())
                    detail = question_ctrl.detail(int(m_q.group(1)), user)
                    self._send_json(200, detail)
                    return

                if path == "/api/admin/users":
                    user = self._require_user()
                    users = admin_ctrl.list_users(user, query)
                    self._send_json(200, {"items": users})
                    return

                if path == "/api/admin/moderation":
                    user = self._require_user()
                    data = admin_ctrl.moderation_dashboard(user)
                    self._send_json(200, data)
                    return

                if path.startswith("/api/"):
                    self._send_json(404, {"error": "Endpoint API tidak ditemukan."})
                    return

                self._serve_static(path)
            except Exception as exc:
                self._handle_error(exc)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()

                if path == "/api/auth/login":
                    res = auth_ctrl.login(body)
                    cookie_val = f"{COOKIE_NAME}={res['token']}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800"
                    self._send_json(200, res, {"Set-Cookie": cookie_val})
                    return

                if path == "/api/auth/register":
                    res = auth_ctrl.register(body)
                    cookie_val = f"{COOKIE_NAME}={res['token']}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800"
                    self._send_json(201, res, {"Set-Cookie": cookie_val})
                    return

                if path == "/api/auth/logout":
                    res = auth_ctrl.logout(self._extract_token())
                    cookie_val = f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
                    self._send_json(200, res, {"Set-Cookie": cookie_val})
                    return

                if path == "/api/notifications/read":
                    user = self._require_user()
                    self._send_json(200, auth_ctrl.mark_notifications_read(user))
                    return

                if path == "/api/questions":
                    user = self._require_user()
                    q = question_ctrl.create(user, body)
                    self._send_json(201, q)
                    return

                m_ans = re.fullmatch(r"/api/questions/(\d+)/answers", path)
                if m_ans:
                    user = self._require_user()
                    ans = question_ctrl.answer(int(m_ans.group(1)), user, body)
                    self._send_json(201, ans)
                    return

                m_res = re.fullmatch(r"/api/questions/(\d+)/resolve", path)
                if m_res:
                    user = self._require_user()
                    q = question_ctrl.resolve(int(m_res.group(1)), user, body)
                    self._send_json(200, q)
                    return

                m_vote = re.fullmatch(r"/api/answers/(\d+)/vote", path)
                if m_vote:
                    user = self._require_user()
                    res = question_ctrl.vote(int(m_vote.group(1)), user, body)
                    self._send_json(200, res)
                    return

                if path == "/api/reports":
                    user = self._require_user()
                    res = question_ctrl.report(user, body)
                    self._send_json(201, res)
                    return

                if path == "/api/admin/users":
                    user = self._require_user()
                    created = admin_ctrl.create_user(user, body)
                    self._send_json(201, created)
                    return

                if path == "/api/admin/moderation/action":
                    user = self._require_user()
                    res = admin_ctrl.moderate_content(user, body)
                    self._send_json(200, res)
                    return

                self._send_json(404, {"error": "Endpoint API tidak ditemukan."})
            except Exception as exc:
                self._handle_error(exc)

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()
                m_user = re.fullmatch(r"/api/admin/users/(\d+)", path)
                if m_user:
                    user = self._require_user()
                    updated = admin_ctrl.update_user(user, int(m_user.group(1)), body)
                    self._send_json(200, updated)
                    return

                self._send_json(404, {"error": "Endpoint API tidak ditemukan."})
            except Exception as exc:
                self._handle_error(exc)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                m_user = re.fullmatch(r"/api/admin/users/(\d+)", path)
                if m_user:
                    user = self._require_user()
                    res = admin_ctrl.delete_user(user, int(m_user.group(1)))
                    self._send_json(200, res)
                    return

                self._send_json(404, {"error": "Endpoint API tidak ditemukan."})
            except Exception as exc:
                self._handle_error(exc)

    return SaintekRequestHandler


def create_server(host: str = "127.0.0.1", port: int = 8000, db_path: str = DB_PATH) -> ThreadingHTTPServer:
    init_db(db_path)
    handler = create_handler(db_path)
    return ThreadingHTTPServer((host, port), handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    server = create_server("127.0.0.1", port, DB_PATH)
    print(f"Saintek Overflow berjalan di http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
        server.server_close()
