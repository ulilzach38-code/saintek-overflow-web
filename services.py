"""
Service layer for Saintek Overflow.
Contains AuthService, QuestionService, PencarianService, VoteService, and AdminService.
"""

import re
import secrets
import threading
from datetime import datetime, timedelta
from typing import Any

from database import (
    DBError,
    DB_PATH,
    UnifiedConnection,
    cache_get,
    cache_invalidate,
    cache_set,
    get_connection,
    hash_password,
    is_postgres_configured,
    verify_password,
)


class ValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ServiceError(Exception):
    def __init__(self, message: str = "Layanan sedang bermasalah", status_code: int = 500):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _make_snippet(text: str, query: str, max_len: int = 180) -> str:
    clean = " ".join(text.split())
    if not query:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    idx = clean.lower().find(query.lower())
    if idx == -1:
        tokens = [t for t in re.split(r"\s+", query.strip()) if len(t) >= 2]
        for tok in tokens:
            idx = clean.lower().find(tok.lower())
            if idx != -1:
                break
    if idx == -1 or len(clean) <= max_len:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    start = max(0, idx - 50)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


_IMAGE_DATA_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$")


def _validate_image_data(image_data: str | None) -> str | None:
    if image_data is None:
        return None
    cleaned = str(image_data).strip()
    if not cleaned:
        return None
    if not _IMAGE_DATA_RE.match(cleaned):
        raise ValidationError("Format gambar harus PNG, JPG, WEBP, atau GIF yang valid.", 400)
    if len(cleaned) > 2_800_000:
        raise ValidationError("Ukuran gambar maksimal 2 MB.", 400)
    return cleaned


class AuthService:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    def login(self, identifier: str, password: str) -> dict[str, Any]:
        identifier = (identifier or "").strip()
        password = password or ""
        if not identifier or not password:
            raise ValidationError("Username/email dan password wajib diisi.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            user = conn.execute(
                """
                SELECT * FROM users
                WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)
                LIMIT 1
                """,
                (identifier, identifier),
            ).fetchone()

            if not user or not verify_password(password, user["password"]):
                raise ValidationError("Username atau password salah.", 401)

            status = user["account_status"]
            if status == "deleted":
                raise ValidationError("Akun ini telah dihapus dari sistem.", 403)
            if status == "suspended":
                raise ValidationError("Akun Anda sedang ditangguhkan (Suspended) oleh Admin.", 403)
            if status == "nonaktif":
                raise ValidationError("Akun Anda berstatus Nonaktif. Hubungi Admin.", 403)

            token = secrets.token_urlsafe(32)
            expires_at = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
                (token, user["user_id"], expires_at),
            )
            conn.commit()
            serialized = self._serialize_user(user)
            cache_set(self.db_path, f"user:{token}", serialized, ttl=30.0)
            return {"token": token, "user": serialized}
        finally:
            conn.close()

    def register(self, payload: dict[str, Any]) -> dict[str, Any]:
        username = (payload.get("username") or "").strip()
        full_name = (payload.get("full_name") or "").strip()
        email = (payload.get("email") or "").strip()
        nim = (payload.get("nim") or "").strip()
        prodi = (payload.get("prodi") or "Teknik Informatika").strip()
        password = payload.get("password") or ""
        role = (payload.get("role") or "mahasiswa").strip().lower()

        if role != "mahasiswa":
            role = "mahasiswa"

        if not username or not full_name or not email or not password:
            raise ValidationError("Semua kolom wajib (Nama, Username, Email, Password) harus diisi.", 400)
        if len(username) < 3:
            raise ValidationError("Username minimal 3 karakter.", 400)
        if "@" not in email or "." not in email.split("@")[-1]:
            raise ValidationError("Format email tidak valid.", 400)
        if len(password) < 6:
            raise ValidationError("Password minimal 6 karakter.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            if conn.execute("SELECT 1 FROM users WHERE LOWER(email) = LOWER(?)", (email,)).fetchone():
                raise ValidationError("Email sudah terdaftar.", 409)
            if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
                raise ValidationError("Username sudah digunakan.", 409)
            if nim and conn.execute("SELECT 1 FROM users WHERE nim = ?", (nim,)).fetchone():
                raise ValidationError("NIM sudah terdaftar.", 409)

            user_id = conn.insert_returning(
                """
                INSERT INTO users (username, full_name, nim, prodi, email, password, role, account_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active')
                """,
                (username, full_name, nim or None, prodi, email, hash_password(password), role),
                "user_id",
            )
            token = secrets.token_urlsafe(32)
            expires_at = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
                (token, user_id, expires_at),
            )
            conn.commit()
            user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            serialized = self._serialize_user(user)
            cache_invalidate(self.db_path, ("stats",))
            cache_set(self.db_path, f"user:{token}", serialized, ttl=30.0)
            return {"token": token, "user": serialized}
        finally:
            conn.close()

    def get_user_by_token(self, token: str | None, conn: UnifiedConnection | None = None) -> dict[str, Any] | None:
        if not token:
            return None
        cached = cache_get(self.db_path, f"user:{token}")
        if cached is not None:
            return cached

        own_conn = conn is None
        active_conn = conn or get_connection(self.db_path)
        try:
            row = active_conn.execute(
                """
                SELECT u.*, s.expires_at
                FROM sessions s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            if not row:
                return None
            if str(row["expires_at"])[:19] < _now_str() or row["account_status"] != "active":
                if active_conn.is_postgres and not active_conn._transactional:
                    # Delete expired session with autocommit=True directly
                    active_conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                else:
                    active_conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                    active_conn.commit()
                return None
            serialized = self._serialize_user(row)
            cache_set(self.db_path, f"user:{token}", serialized, ttl=30.0)
            return serialized
        finally:
            if own_conn:
                active_conn.close()

    def logout(self, token: str | None) -> None:
        if not token:
            return
        cache_invalidate(self.db_path, (f"user:{token}",))
        conn = get_connection(self.db_path, transactional=True)
        try:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
        finally:
            conn.close()

    def get_notifications(self, user_id: int, conn: UnifiedConnection | None = None) -> list[dict[str, Any]]:
        cache_key = f"notif:{user_id}"
        cached = cache_get(self.db_path, cache_key)
        if cached is not None:
            return cached

        own_conn = conn is None
        active_conn = conn or get_connection(self.db_path)
        try:
            rows = active_conn.execute(
                """
                SELECT notification_id, message, question_id, is_read, created_at
                FROM notifications
                WHERE user_id = ?
                ORDER BY notification_id DESC
                LIMIT 20
                """,
                (user_id,),
            ).fetchall()
            res = [dict(r) for r in rows]
            cache_set(self.db_path, cache_key, res, ttl=15.0)
            return res
        finally:
            if own_conn:
                active_conn.close()

    def mark_notifications_read(self, user_id: int) -> None:
        conn = get_connection(self.db_path, transactional=True)
        try:
            conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
            cache_invalidate(self.db_path, (f"notif:{user_id}",))
        finally:
            conn.close()

    @staticmethod
    def _serialize_user(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "user_id": row["user_id"],
            "username": row["username"],
            "full_name": row["full_name"],
            "nim": row["nim"],
            "prodi": row["prodi"],
            "email": row["email"],
            "role": row["role"],
            "account_status": row["account_status"],
            "created_at": str(row["created_at"])[:19],
        }


class PencarianService:
    """
    Implements Full-Text Search (FR-04, FR-08, UC-04, Activity Diagram, Sequence Diagram).
    """

    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    def validate_keyword(self, keyword: str, is_search_action: bool = True) -> str:
        cleaned = (keyword or "").strip()
        if is_search_action:
            if not cleaned or len(cleaned) < 3:
                raise ValidationError("Masukkan minimal 3 karakter untuk mencari.", 400)
        elif cleaned and len(cleaned) < 3:
            raise ValidationError("Masukkan minimal 3 karakter untuk mencari.", 400)
        return cleaned

    def execute_search(
        self,
        keyword: str = "",
        category_id: int | None = None,
        is_search_action: bool = False,
        tag_filter: str = "",
        conn: UnifiedConnection | None = None,
    ) -> dict[str, Any]:
        cleaned_kw = self.validate_keyword(keyword, is_search_action=is_search_action)
        cleaned_tag = (tag_filter or "").strip().lower()

        cache_key = f"search:{category_id}:{cleaned_kw.lower()}:tag:{(tag_filter or '').strip().lower()}"
        cached = cache_get(self.db_path, cache_key)
        if cached is not None:
            return cached

        own_conn = conn is None
        try:
            active_conn = conn or get_connection(self.db_path)
        except DBError as exc:
            raise ServiceError("Layanan sedang bermasalah") from exc

        try:
            where_clauses = ["q.is_hidden = 0"]
            params: list[Any] = []

            if category_id is not None:
                where_clauses.append("q.category_id = ?")
                params.append(category_id)

            sql = f"""
                SELECT
                    q.question_id,
                    q.user_id,
                    q.category_id,
                    q.title,
                    q.description,
                    q.tags,
                    q.status,
                    q.edited_by_admin,
                    q.views,
                    q.created_at,
                    CASE WHEN q.image_url IS NOT NULL AND q.image_url != '' THEN 1 ELSE 0 END AS has_image,
                    u.username AS author_username,
                    u.full_name AS author_name,
                    u.role AS author_role,
                    c.category_name,
                    (SELECT COUNT(*) FROM answers a WHERE a.question_id = q.question_id AND a.is_hidden = 0) AS answer_count,
                    (SELECT COALESCE(SUM(a.score), 0) FROM answers a WHERE a.question_id = q.question_id AND a.is_hidden = 0) AS total_answer_score
                FROM questions q
                JOIN users u ON u.user_id = q.user_id
                JOIN categories c ON c.category_id = q.category_id
                WHERE {' AND '.join(where_clauses)}
                ORDER BY q.created_at DESC, q.question_id DESC
            """
            rows = active_conn.execute(sql, params).fetchall()

            # Load non-hidden answers text for full-text search across answers too
            answers_by_q: dict[int, list[str]] = {}
            if cleaned_kw:
                ans_rows = active_conn.execute(
                    "SELECT question_id, answer_text FROM answers WHERE is_hidden = 0"
                ).fetchall()
                for ar in ans_rows:
                    answers_by_q.setdefault(ar["question_id"], []).append(ar["answer_text"])

            results: list[dict[str, Any]] = []
            tokens = [t.lower() for t in re.split(r"\s+", cleaned_kw) if len(t) >= 2] if cleaned_kw else []
            phrase = cleaned_kw.lower()

            for row in rows:
                item = dict(row)
                if cleaned_tag:
                    question_tags = [tag.strip().lower() for tag in (item.get("tags") or "").split(",")]
                    if cleaned_tag not in question_tags:
                        continue
                if not cleaned_kw:
                    item["relevance_score"] = 0
                    item["snippet"] = _make_snippet(item["description"], "")
                    results.append(item)
                    continue

                title_l = item["title"].lower()
                desc_l = item["description"].lower()
                tags_l = item["tags"].lower()
                ans_joined_l = " ".join(answers_by_q.get(item["question_id"], [])).lower()

                score = 0
                if phrase in title_l:
                    score += 20
                if phrase in tags_l:
                    score += 12
                if phrase in desc_l:
                    score += 8
                if phrase in ans_joined_l:
                    score += 5

                matched_tokens = 0
                for tok in tokens:
                    tok_hit = False
                    if tok in title_l:
                        score += 10 * title_l.count(tok)
                        tok_hit = True
                    if tok in tags_l:
                        score += 6
                        tok_hit = True
                    if tok in desc_l:
                        score += 4 * min(3, desc_l.count(tok))
                        tok_hit = True
                    if tok in ans_joined_l:
                        score += 2 * min(3, ans_joined_l.count(tok))
                        tok_hit = True
                    if tok_hit:
                        matched_tokens += 1

                if score > 0 and (len(tokens) <= 1 or matched_tokens >= 1):
                    item["relevance_score"] = score
                    # Pick best snippet from description or matching answer
                    if phrase in desc_l or any(t in desc_l for t in tokens):
                        item["snippet"] = _make_snippet(item["description"], cleaned_kw)
                    elif ans_joined_l:
                        matched_ans = next(
                            (a for a in answers_by_q.get(item["question_id"], []) if phrase in a.lower() or any(t in a.lower() for t in tokens)),
                            item["description"],
                        )
                        item["snippet"] = "Jawaban terkait: " + _make_snippet(matched_ans, cleaned_kw)
                    else:
                        item["snippet"] = _make_snippet(item["description"], cleaned_kw)
                    results.append(item)

            if cleaned_kw:
                results.sort(key=lambda r: (r["relevance_score"], r["answer_count"], r["created_at"]), reverse=True)

            empty_message = None
            if not results:
                if cleaned_tag:
                    empty_message = f'Belum ada pertanyaan dengan hashtag "#{cleaned_tag}".'
                elif cleaned_kw:
                    empty_message = "Pencarian tidak ditemukan. Coba gunakan kata kunci lain."
                else:
                    empty_message = "Belum ada pertanyaan yang tersedia."

            payload = {
                "items": results,
                "total": len(results),
                "keyword": cleaned_kw,
                "empty_message": empty_message,
            }
            cache_set(self.db_path, cache_key, payload, ttl=20.0)
            return payload
        except DBError as exc:
            raise ServiceError("Layanan sedang bermasalah") from exc
        finally:
            if own_conn:
                active_conn.close()


def _increment_views_async(db_path: str, question_id: int) -> None:
    def _worker() -> None:
        conn = None
        try:
            conn = get_connection(db_path)
            conn.execute("UPDATE questions SET views = views + 1 WHERE question_id = ?", (question_id,))
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    threading.Thread(target=_worker, daemon=True).start()


class QuestionService:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    def list_categories(self, conn: UnifiedConnection | None = None) -> list[dict[str, Any]]:
        cached = cache_get(self.db_path, "categories")
        if cached is not None:
            return cached

        own_conn = conn is None
        active_conn = conn or get_connection(self.db_path)
        try:
            rows = active_conn.execute(
                """
                SELECT c.category_id, c.category_name, COUNT(q.question_id) AS question_count
                FROM categories c
                JOIN questions q ON q.category_id = c.category_id AND q.is_hidden = 0
                GROUP BY c.category_id, c.category_name
                ORDER BY c.category_name ASC
                """
            ).fetchall()
            res = [{"category_id": r["category_id"], "category_name": r["category_name"], "question_count": int(r["question_count"])} for r in rows]
            cache_set(self.db_path, "categories", res, ttl=30.0)
            return res
        finally:
            if own_conn:
                active_conn.close()

    def get_stats(self, conn: UnifiedConnection | None = None) -> dict[str, int]:
        cached = cache_get(self.db_path, "stats")
        if cached is not None:
            return cached

        own_conn = conn is None
        active_conn = conn or get_connection(self.db_path)
        try:
            row = active_conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM questions WHERE is_hidden = 0) AS total_questions,
                    (SELECT COUNT(*) FROM questions WHERE is_hidden = 0 AND status = 'Open') AS open_count,
                    (SELECT COUNT(*) FROM questions WHERE is_hidden = 0 AND status = 'Answered') AS answered_count,
                    (SELECT COUNT(*) FROM questions WHERE is_hidden = 0 AND status = 'Resolved') AS resolved_count,
                    (SELECT COUNT(*) FROM answers WHERE is_hidden = 0) AS total_answers,
                    (SELECT COUNT(DISTINCT a.user_id) FROM answers a JOIN users u ON u.user_id = a.user_id WHERE a.is_hidden = 0 AND u.account_status = 'active' AND u.role = 'mahasiswa' AND (SELECT COUNT(*) FROM answers ax JOIN questions qx ON qx.question_id = ax.question_id WHERE ax.user_id = a.user_id AND ax.is_hidden = 0 AND qx.is_hidden = 0) >= 10 AND (SELECT COUNT(vx.vote_id) FROM votes vx JOIN answers ax ON ax.answer_id = vx.answer_id JOIN questions qx ON qx.question_id = ax.question_id WHERE ax.user_id = a.user_id AND ax.is_hidden = 0 AND qx.is_hidden = 0) >= 5 AND (SELECT AVG(vx.rating) FROM votes vx JOIN answers ax ON ax.answer_id = vx.answer_id JOIN questions qx ON qx.question_id = ax.question_id WHERE ax.user_id = a.user_id AND ax.is_hidden = 0 AND qx.is_hidden = 0) >= 4.5) AS active_tutors
                """
            ).fetchone()
            res = {
                "total_questions": int(row["total_questions"] or 0),
                "open_count": int(row["open_count"] or 0),
                "answered_count": int(row["answered_count"] or 0),
                "resolved_count": int(row["resolved_count"] or 0),
                "total_answers": int(row["total_answers"] or 0),
                "active_tutors": int(row["active_tutors"] or 0),
            }
            cache_set(self.db_path, "stats", res, ttl=30.0)
            return res
        finally:
            if own_conn:
                active_conn.close()

    def get_user_activity(self, user_id: int) -> dict[str, list[dict[str, Any]]]:
        conn = get_connection(self.db_path)
        try:
            question_rows = conn.execute(
                """
                SELECT q.question_id, q.title, q.status, q.created_at, q.is_hidden,
                       (SELECT COUNT(*) FROM answers a
                        WHERE a.question_id = q.question_id AND a.is_hidden = 0) AS answer_count
                FROM questions q
                WHERE q.user_id = ? AND q.is_hidden = 0
                ORDER BY q.created_at DESC, q.question_id DESC
                """,
                (user_id,),
            ).fetchall()
            answer_rows = conn.execute(
                """
                SELECT a.answer_id, a.question_id, q.title AS question_title,
                       q.status AS question_status, q.is_hidden AS question_hidden,
                       a.answer_text, a.created_at,
                       a.is_accepted, a.is_hidden, a.edited_by_admin
                FROM answers a
                JOIN questions q ON q.question_id = a.question_id
                WHERE a.user_id = ? AND a.is_hidden = 0 AND q.is_hidden = 0
                ORDER BY a.created_at DESC, a.answer_id DESC
                """,
                (user_id,),
            ).fetchall()
            rating_rows = conn.execute(
                """
                SELECT v.vote_id, v.answer_id,
                       COALESCE(v.rating, CASE WHEN v.vote_type = 'downvote' THEN 1 ELSE 5 END) AS rating,
                       v.created_at, a.answer_text, a.is_hidden AS answer_hidden,
                       q.question_id, q.title AS question_title, u.full_name AS answer_author
                FROM votes v
                JOIN answers a ON a.answer_id = v.answer_id
                JOIN questions q ON q.question_id = a.question_id
                JOIN users u ON u.user_id = a.user_id
                WHERE v.user_id = ?
                ORDER BY v.created_at DESC, v.vote_id DESC
                """,
                (user_id,),
            ).fetchall()
            user_role_row = conn.execute("SELECT role FROM users WHERE user_id = ?", (user_id,)).fetchone()
            user_role = user_role_row["role"] if user_role_row else None
            achievement_row = conn.execute(
                """
                SELECT COUNT(DISTINCT a.answer_id) AS answer_count,
                       COUNT(v.vote_id) AS rating_count,
                       COALESCE(AVG(v.rating), 0) AS avg_rating
                FROM answers a
                JOIN questions q ON q.question_id = a.question_id
                LEFT JOIN votes v ON v.answer_id = a.answer_id
                WHERE a.user_id = ? AND a.is_hidden = 0 AND q.is_hidden = 0
                """,
                (user_id,),
            ).fetchone()
            answer_count = int(achievement_row["answer_count"] or 0)
            rating_count = int(achievement_row["rating_count"] or 0)
            avg_rating = round(float(achievement_row["avg_rating"] or 0), 2)
            has_tutor_badge = user_role == "mahasiswa" and answer_count >= 10 and rating_count >= 5 and avg_rating >= 4.5
            return {
                "achievement": {
                    "has_tutor_badge": has_tutor_badge,
                    "answer_count": answer_count,
                    "rating_count": rating_count,
                    "avg_rating": avg_rating,
                    "answer_target": 10,
                    "rating_target": 5,
                    "minimum_rating": 4.5,
                },
                "questions": [
                    {
                        "question_id": row["question_id"],
                        "title": row["title"],
                        "status": row["status"],
                        "created_at": str(row["created_at"])[:19],
                        "is_hidden": bool(row["is_hidden"]),
                        "answer_count": int(row["answer_count"] or 0),
                    }
                    for row in question_rows
                ],
                "answers": [
                    {
                        "answer_id": row["answer_id"],
                        "question_id": row["question_id"],
                        "question_title": row["question_title"],
                        "question_status": row["question_status"],
                        "question_hidden": bool(row["question_hidden"]),
                        "answer_text": row["answer_text"],
                        "created_at": str(row["created_at"])[:19],
                        "is_accepted": bool(row["is_accepted"]),
                        "is_hidden": bool(row["is_hidden"]),
                        "edited_by_admin": bool(row["edited_by_admin"]),
                    }
                    for row in answer_rows
                ],
                "ratings": [
                    {
                        "vote_id": row["vote_id"],
                        "answer_id": row["answer_id"],
                        "rating": int(row["rating"]),
                        "created_at": str(row["created_at"])[:19],
                        "answer_text": row["answer_text"],
                        "answer_hidden": bool(row["answer_hidden"]),
                        "question_id": row["question_id"],
                        "question_title": row["question_title"],
                        "answer_author": row["answer_author"],
                    }
                    for row in rating_rows
                ],
            }
        finally:
            conn.close()

    def delete_user_question(self, question_id: int, user: dict[str, Any]) -> dict[str, str]:
        conn = get_connection(self.db_path, transactional=True)
        try:
            row = conn.execute(
                "SELECT user_id, is_hidden FROM questions WHERE question_id = ?",
                (question_id,),
            ).fetchone()
            if not row:
                raise ValidationError("Pertanyaan tidak ditemukan.", 404)
            if int(row["user_id"]) != int(user["user_id"]):
                raise ValidationError("Anda hanya dapat menghapus pertanyaan milik sendiri.", 403)
            if row["is_hidden"]:
                return {"message": "Pertanyaan sudah dihapus dari forum."}

            conn.execute("UPDATE questions SET is_hidden = 1 WHERE question_id = ?", (question_id,))
            conn.commit()
            cache_invalidate(self.db_path)
            return {"message": "Pertanyaan berhasil dihapus dari forum."}
        finally:
            conn.close()

    def delete_user_answer(self, answer_id: int, user: dict[str, Any]) -> dict[str, str]:
        conn = get_connection(self.db_path, transactional=True)
        try:
            row = conn.execute(
                """
                SELECT a.user_id, a.question_id, a.is_hidden, a.is_accepted, q.status
                FROM answers a
                JOIN questions q ON q.question_id = a.question_id
                WHERE a.answer_id = ?
                """,
                (answer_id,),
            ).fetchone()
            if not row:
                raise ValidationError("Jawaban tidak ditemukan.", 404)
            if int(row["user_id"]) != int(user["user_id"]):
                raise ValidationError("Anda hanya dapat menghapus jawaban milik sendiri.", 403)
            if row["is_hidden"]:
                return {"message": "Jawaban sudah dihapus dari forum."}

            conn.execute(
                "UPDATE answers SET is_hidden = 1, is_accepted = 0 WHERE answer_id = ?",
                (answer_id,),
            )
            if row["is_accepted"]:
                remaining = conn.execute(
                    "SELECT COUNT(*) AS count FROM answers WHERE question_id = ? AND is_hidden = 0",
                    (row["question_id"],),
                ).fetchone()
                next_status = "Answered" if int(remaining["count"] or 0) else "Open"
                conn.execute(
                    "UPDATE answers SET is_accepted = 0 WHERE question_id = ? AND is_accepted = 1",
                    (row["question_id"],),
                )
                conn.execute(
                    "UPDATE questions SET status = ? WHERE question_id = ?",
                    (next_status, row["question_id"]),
                )
            else:
                remaining = conn.execute(
                    "SELECT COUNT(*) AS count FROM answers WHERE question_id = ? AND is_hidden = 0",
                    (row["question_id"],),
                ).fetchone()
                if not int(remaining["count"] or 0) and row["status"] == "Answered":
                    conn.execute(
                        "UPDATE questions SET status = 'Open' WHERE question_id = ?",
                        (row["question_id"],),
                    )

            conn.commit()
            cache_invalidate(self.db_path)
            return {"message": "Jawaban berhasil dihapus dari forum."}
        finally:
            conn.close()

    def create_question(self, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        if user["role"] not in ("mahasiswa", "dosen", "admin"):
            raise ValidationError("Anda tidak memiliki izin mengajukan pertanyaan.", 403)

        title = (payload.get("title") or "").strip()
        description = (payload.get("description") or "").strip()
        tags = (payload.get("tags") or "").strip()
        category_id = payload.get("category_id")
        category_name = " ".join((payload.get("category_name") or "").split())
        image_url = _validate_image_data(payload.get("image_url"))

        if not title or not description:
            raise ValidationError("Judul dan deskripsi wajib diisi.", 400)
        if len(title) < 8:
            raise ValidationError("Judul pertanyaan minimal 8 karakter agar jelas.", 400)
        if len(description) < 15:
            raise ValidationError("Deskripsi pertanyaan minimal 15 karakter.", 400)
        if category_name and (len(category_name) < 2 or len(category_name) > 80):
            raise ValidationError("Nama kategori harus antara 2 hingga 80 karakter.", 400)

        clean_tags = ", ".join(dict.fromkeys(t.strip().lower() for t in tags.split(",") if t.strip()))

        conn = get_connection(self.db_path, transactional=True)
        q_id: int | None = None
        try:
            if not category_id and not category_name:
                category_name = "Umum"
            if category_name:
                existing_cat = conn.execute(
                    "SELECT category_id FROM categories WHERE LOWER(category_name) = LOWER(?)",
                    (category_name,),
                ).fetchone()
                if existing_cat:
                    cat_id_int = int(existing_cat["category_id"])
                else:
                    cat_id_int = conn.insert_returning(
                        "INSERT INTO categories (category_name) VALUES (?)",
                        (category_name,),
                        "category_id",
                    )
            else:
                try:
                    cat_id_int = int(category_id)
                except (TypeError, ValueError) as exc:
                    raise ValidationError("Kategori tidak valid.", 400) from exc
                cat = conn.execute("SELECT 1 FROM categories WHERE category_id = ?", (cat_id_int,)).fetchone()
                if not cat:
                    raise ValidationError("Kategori tidak ditemukan.", 404)

            q_id = conn.insert_returning(
                """
                INSERT INTO questions (user_id, category_id, title, description, tags, image_url, status)
                VALUES (?, ?, ?, ?, ?, ?, 'Open')
                """,
                (user["user_id"], cat_id_int, title, description, clean_tags, image_url),
                "question_id",
            )
            conn.commit()
            cache_invalidate(self.db_path, ("search:", "categories", "stats"))
        finally:
            conn.close()

        return self.get_question_detail(q_id, current_user=user, increment_view=False)

    def get_question_detail(
        self,
        question_id: int,
        current_user: dict[str, Any] | None = None,
        increment_view: bool = True,
    ) -> dict[str, Any]:
        uid = int(current_user["user_id"]) if current_user else -1
        cache_key = f"qdetail:{question_id}:u{uid}"
        cached = cache_get(self.db_path, cache_key)
        if cached is not None:
            res = dict(cached)
            if increment_view:
                res["views"] = (res.get("views") or 0) + 1
                _increment_views_async(self.db_path, question_id)
            return res

        conn = get_connection(self.db_path)
        try:
            q_row = conn.execute(
                """
                SELECT q.*, u.username AS author_username, u.full_name AS author_name,
                       u.role AS author_role, u.prodi AS author_prodi, c.category_name
                FROM questions q
                JOIN users u ON u.user_id = q.user_id
                JOIN categories c ON c.category_id = q.category_id
                WHERE q.question_id = ? AND q.is_hidden = 0
                """,
                (question_id,),
            ).fetchone()
            if not q_row:
                raise ValidationError("Pertanyaan tidak ditemukan atau telah dihapus.", 404)

            ans_rows = conn.execute(
                """
                SELECT a.*, u.username AS author_username, u.full_name AS author_name,
                       u.role AS author_role, u.prodi AS author_prodi,
                       confirmer.full_name AS confirmed_by_name,
                       COALESCE(AVG(COALESCE(v.rating, CASE WHEN v.vote_type = 'downvote' THEN 1 ELSE 5 END)), 0) AS avg_rating,
                       COUNT(v.vote_id) AS rating_count,
                       MAX(CASE WHEN v.user_id = ? THEN COALESCE(v.rating, CASE WHEN v.vote_type = 'downvote' THEN 1 ELSE 5 END) ELSE NULL END) AS user_rating,
                       (SELECT COUNT(*) FROM answers ax JOIN questions qx ON qx.question_id = ax.question_id WHERE ax.user_id = a.user_id AND ax.is_hidden = 0 AND qx.is_hidden = 0) AS author_answer_count,
                       (SELECT COUNT(vx.vote_id) FROM votes vx JOIN answers ax ON ax.answer_id = vx.answer_id JOIN questions qx ON qx.question_id = ax.question_id WHERE ax.user_id = a.user_id AND ax.is_hidden = 0 AND qx.is_hidden = 0) AS author_rating_count,
                       (SELECT AVG(vx.rating) FROM votes vx JOIN answers ax ON ax.answer_id = vx.answer_id JOIN questions qx ON qx.question_id = ax.question_id WHERE ax.user_id = a.user_id AND ax.is_hidden = 0 AND qx.is_hidden = 0) AS author_avg_rating
                FROM answers a
                JOIN users u ON u.user_id = a.user_id
                LEFT JOIN votes v ON v.answer_id = a.answer_id
                LEFT JOIN users confirmer ON confirmer.user_id = a.confirmed_by
                WHERE a.question_id = ? AND a.is_hidden = 0
                GROUP BY a.answer_id, u.username, u.full_name, u.role, u.prodi, confirmer.full_name
                ORDER BY a.is_accepted DESC, avg_rating DESC, rating_count DESC, a.created_at ASC
                """,
                (uid, question_id),
            ).fetchall()

            comment_rows = conn.execute(
                """SELECT ac.comment_id, ac.answer_id, ac.user_id, ac.comment_text, ac.created_at,
                          u.full_name AS author_name, u.role AS author_role, u.prodi AS author_prodi
                   FROM answer_comments ac JOIN answers a ON a.answer_id = ac.answer_id
                   JOIN users u ON u.user_id = ac.user_id
                   WHERE a.question_id = ? AND a.is_hidden = 0
                   ORDER BY ac.created_at ASC, ac.comment_id ASC""", (question_id,),
            ).fetchall()
            comments_by_answer: dict[int, list[dict[str, Any]]] = {}
            for comment_row in comment_rows:
                comment = dict(comment_row)
                comments_by_answer.setdefault(int(comment["answer_id"]), []).append(comment)

            if increment_view:
                if is_postgres_configured(self.db_path):
                    _increment_views_async(self.db_path, question_id)
                else:
                    conn.execute("UPDATE questions SET views = views + 1 WHERE question_id = ?", (question_id,))
                    conn.commit()

            question = dict(q_row)
            if increment_view:
                question["views"] = (question["views"] or 0) + 1

            answers = []
            for a in ans_rows:
                ad = dict(a)
                ad["avg_rating"] = round(float(ad.get("avg_rating") or 0), 1)
                ad["rating_count"] = int(ad.get("rating_count") or 0)
                ad["user_rating"] = int(ad["user_rating"]) if ad.get("user_rating") is not None else None
                ad["comments"] = comments_by_answer.get(int(ad["answer_id"]), [])
                ad["has_tutor_badge"] = (
                    ad.get("author_role") == "mahasiswa"
                    and int(ad.get("author_answer_count") or 0) >= 10
                    and int(ad.get("author_rating_count") or 0) >= 5
                    and float(ad.get("author_avg_rating") or 0) >= 4.5
                )
                answers.append(ad)

            question["answers"] = answers
            cache_set(self.db_path, cache_key, question, ttl=20.0)
            return question
        finally:
            conn.close()

    def create_answer(self, question_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        answer_text = (payload.get("answer_text") or "").strip()
        image_url = _validate_image_data(payload.get("image_url"))
        if not answer_text or len(answer_text) < 10:
            raise ValidationError("Jawaban tidak boleh kosong dan minimal 10 karakter.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            q_row = conn.execute(
                "SELECT question_id, user_id, title, status, is_hidden FROM questions WHERE question_id = ?",
                (question_id,),
            ).fetchone()
            if not q_row or q_row["is_hidden"]:
                raise ValidationError("Pertanyaan tidak ditemukan.", 404)

            ans_id = conn.insert_returning(
                "INSERT INTO answers (question_id, user_id, answer_text, image_url) VALUES (?, ?, ?, ?)",
                (question_id, user["user_id"], answer_text, image_url),
                "answer_id",
            )
            if q_row["status"] == "Open":
                conn.execute("UPDATE questions SET status = 'Answered' WHERE question_id = ?", (question_id,))

            if q_row["user_id"] != user["user_id"]:
                conn.execute(
                    "INSERT INTO notifications (user_id, message, question_id) VALUES (?, ?, ?)",
                    (
                        q_row["user_id"],
                        f"{user['full_name']} ({user['role'].capitalize()}) menjawab pertanyaan Anda: \"{q_row['title'][:60]}\"",
                        question_id,
                    ),
                )
            conn.commit()
            cache_invalidate(self.db_path, ("search:", "stats", f"qdetail:{question_id}:", f"notif:{q_row['user_id']}"))
            row = conn.execute(
                """
                SELECT a.*, u.username AS author_username, u.full_name AS author_name,
                       u.role AS author_role, u.prodi AS author_prodi
                FROM answers a
                JOIN users u ON u.user_id = a.user_id
                WHERE a.answer_id = ?
                """,
                (ans_id,),
            ).fetchone()
            res = dict(row)
            res["avg_rating"] = 0.0
            res["rating_count"] = 0
            res["user_rating"] = None
            return res
        finally:
            conn.close()

    def create_answer_comment(self, answer_id: int, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        comment_text = (payload.get("comment_text") or "").strip()
        if len(comment_text) < 2 or len(comment_text) > 1000:
            raise ValidationError("Komentar harus berisi 2–1000 karakter.", 400)
        conn = get_connection(self.db_path, transactional=True)
        try:
            answer = conn.execute(
                """SELECT a.answer_id, a.question_id, a.user_id, a.is_hidden, q.is_hidden AS question_hidden
                   FROM answers a JOIN questions q ON q.question_id = a.question_id
                   WHERE a.answer_id = ?""", (answer_id,),
            ).fetchone()
            if not answer or answer["is_hidden"] or answer["question_hidden"]:
                raise ValidationError("Jawaban tidak ditemukan atau telah dihapus.", 404)
            comment_id = conn.insert_returning(
                "INSERT INTO answer_comments (answer_id, user_id, comment_text) VALUES (?, ?, ?)",
                (answer_id, user["user_id"], comment_text), "comment_id",
            )
            if int(answer["user_id"]) != int(user["user_id"]):
                conn.execute(
                    "INSERT INTO notifications (user_id, message, question_id) VALUES (?, ?, ?)",
                    (answer["user_id"], f"{user['full_name']} membalas jawaban Anda.", answer["question_id"]),
                )
            row = conn.execute(
                """SELECT ac.comment_id, ac.answer_id, ac.user_id, ac.comment_text, ac.created_at,
                          u.full_name AS author_name, u.role AS author_role, u.prodi AS author_prodi
                   FROM answer_comments ac JOIN users u ON u.user_id = ac.user_id
                   WHERE ac.comment_id = ?""", (comment_id,),
            ).fetchone()
            conn.commit()
            cache_invalidate(self.db_path, (f"qdetail:{answer['question_id']}:", f"notif:{answer['user_id']}"))
            return dict(row)
        finally:
            conn.close()

    def resolve_question(self, question_id: int, user: dict[str, Any], answer_id: int | None = None) -> dict[str, Any]:
        conn = get_connection(self.db_path, transactional=True)
        try:
            q_row = conn.execute(
                "SELECT * FROM questions WHERE question_id = ? AND is_hidden = 0",
                (question_id,),
            ).fetchone()
            if not q_row:
                raise ValidationError("Pertanyaan tidak ditemukan.", 404)

            if user["user_id"] != q_row["user_id"] and user["role"] not in ("dosen", "admin"):
                raise ValidationError("Hanya pemilik pertanyaan, Dosen, atau Admin yang dapat menandai selesai.", 403)

            ans_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM answers WHERE question_id = ? AND is_hidden = 0",
                (question_id,),
            ).fetchone()["cnt"]
            if ans_count == 0:
                raise ValidationError("Pertanyaan belum memiliki jawaban untuk diselesaikan.", 400)

            if answer_id is not None:
                if user.get("role") != "dosen":
                    raise ValidationError("Hanya Dosen yang dapat mengonfirmasi jawaban terbaik.", 403)
                ans = conn.execute(
                    "SELECT 1 FROM answers WHERE answer_id = ? AND question_id = ? AND is_hidden = 0",
                    (answer_id, question_id),
                ).fetchone()
                if not ans:
                    raise ValidationError("Jawaban tidak ditemukan pada pertanyaan ini.", 404)
                conn.execute(
                    "UPDATE answers SET is_accepted = 0, confirmed_by = NULL WHERE question_id = ?",
                    (question_id,),
                )
                conn.execute(
                    "UPDATE answers SET is_accepted = 1, confirmed_by = ? WHERE answer_id = ?",
                    (user["user_id"], answer_id),
                )

            conn.execute("UPDATE questions SET status = 'Resolved' WHERE question_id = ?", (question_id,))
            conn.commit()
            cache_invalidate(self.db_path, ("search:", "stats", f"qdetail:{question_id}:"))
        finally:
            conn.close()

        return self.get_question_detail(question_id, current_user=user, increment_view=False)

    def confirm_best_answer(self, answer_id: int, user: dict[str, Any]) -> dict[str, Any]:
        if user.get("role") != "dosen":
            raise ValidationError("Hanya Dosen yang dapat mengonfirmasi jawaban terbaik.", 403)
        conn = get_connection(self.db_path, transactional=True)
        try:
            answer = conn.execute(
                """SELECT a.answer_id, a.question_id
                   FROM answers a JOIN questions q ON q.question_id = a.question_id
                   WHERE a.answer_id = ? AND a.is_hidden = 0 AND q.is_hidden = 0""",
                (answer_id,),
            ).fetchone()
            if not answer:
                raise ValidationError("Jawaban tidak ditemukan atau telah dihapus.", 404)
            conn.execute(
                "UPDATE answers SET is_accepted = 0, confirmed_by = NULL WHERE question_id = ?",
                (answer["question_id"],),
            )
            conn.execute(
                "UPDATE answers SET is_accepted = 1, confirmed_by = ? WHERE answer_id = ?",
                (user["user_id"], answer_id),
            )
            conn.commit()
            cache_invalidate(self.db_path, (f"qdetail:{answer['question_id']}:",))
        finally:
            conn.close()
        return self.get_question_detail(int(answer["question_id"]), current_user=user, increment_view=False)

    def revoke_best_answer(self, answer_id: int, user: dict[str, Any]) -> dict[str, Any]:
        if user.get("role") != "dosen":
            raise ValidationError("Hanya Dosen yang dapat mencabut konfirmasi jawaban terbaik.", 403)
        conn = get_connection(self.db_path, transactional=True)
        try:
            answer = conn.execute(
                """SELECT answer_id, question_id FROM answers
                   WHERE answer_id = ? AND is_hidden = 0 AND is_accepted = 1""",
                (answer_id,),
            ).fetchone()
            if not answer:
                raise ValidationError("Konfirmasi jawaban tidak ditemukan.", 404)
            conn.execute(
                "UPDATE answers SET is_accepted = 0, confirmed_by = NULL WHERE answer_id = ?",
                (answer_id,),
            )
            conn.commit()
            cache_invalidate(self.db_path, (f"qdetail:{answer['question_id']}:",))
        finally:
            conn.close()
        return self.get_question_detail(int(answer["question_id"]), current_user=user, increment_view=False)

    def report_content(self, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        question_id = payload.get("question_id")
        answer_id = payload.get("answer_id")
        reason = (payload.get("reason") or "").strip()

        if not question_id and not answer_id:
            raise ValidationError("Target laporan (pertanyaan atau jawaban) harus ditentukan.", 400)
        if not reason or len(reason) < 5:
            raise ValidationError("Alasan pelaporan minimal 5 karakter.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            if question_id:
                exists = conn.execute("SELECT 1 FROM questions WHERE question_id = ? AND is_hidden = 0", (question_id,)).fetchone()
                if not exists:
                    raise ValidationError("Pertanyaan tidak ditemukan.", 404)
            if answer_id:
                exists = conn.execute("SELECT 1 FROM answers WHERE answer_id = ? AND is_hidden = 0", (answer_id,)).fetchone()
                if not exists:
                    raise ValidationError("Jawaban tidak ditemukan.", 404)

            report_id = conn.insert_returning(
                """
                INSERT INTO reports (reporter_id, question_id, answer_id, reason, status)
                VALUES (?, ?, ?, ?, 'pending')
                """,
                (user["user_id"], question_id, answer_id, reason),
                "report_id",
            )
            conn.commit()
            return {"report_id": report_id, "message": "Laporan telah dikirim ke tim Admin untuk ditinjau."}
        finally:
            conn.close()


class VoteService:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    def toggle_vote(self, answer_id: int, user: dict[str, Any], payload: dict[str, Any] | str) -> dict[str, Any]:
        rating_val: int | None = None
        if isinstance(payload, dict):
            if payload.get("rating") is not None:
                try:
                    rating_val = int(payload["rating"])
                except (TypeError, ValueError) as exc:
                    raise ValidationError("Rating bintang harus berupa angka 1 sampai 5.", 400) from exc
            elif payload.get("vote_type") in ("upvote", "downvote"):
                rating_val = 5 if payload["vote_type"] == "upvote" else 1
        elif payload in ("upvote", "downvote"):
            rating_val = 5 if payload == "upvote" else 1

        if rating_val is None or rating_val < 1 or rating_val > 5:
            raise ValidationError("Rating bintang harus bernilai antara 1 hingga 5.", 400)

        vote_type = "upvote" if rating_val >= 4 else "downvote"

        conn = get_connection(self.db_path, transactional=True)
        try:
            ans = conn.execute(
                "SELECT answer_id, question_id, score, is_hidden FROM answers WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
            if not ans or ans["is_hidden"]:
                raise ValidationError("Jawaban tidak ditemukan.", 404)

            existing = conn.execute(
                "SELECT vote_id, COALESCE(rating, CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END) AS rating FROM votes WHERE user_id = ? AND answer_id = ?",
                (user["user_id"], answer_id),
            ).fetchone()

            new_user_rating: int | None = rating_val
            if existing is None:
                conn.execute(
                    "INSERT INTO votes (user_id, answer_id, vote_type, rating) VALUES (?, ?, ?, ?)",
                    (user["user_id"], answer_id, vote_type, rating_val),
                )
            elif int(existing["rating"]) == rating_val:
                # Clicking the same star again cancels the rating
                conn.execute("DELETE FROM votes WHERE vote_id = ?", (existing["vote_id"],))
                new_user_rating = None
            else:
                conn.execute(
                    "UPDATE votes SET vote_type = ?, rating = ?, created_at = ? WHERE vote_id = ?",
                    (vote_type, rating_val, _now_str(), existing["vote_id"]),
                )

            agg = conn.execute(
                """
                SELECT COALESCE(AVG(COALESCE(rating, CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END)), 0) AS avg_rating,
                       COUNT(*) AS rating_count,
                       COALESCE(SUM(COALESCE(rating, CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END)), 0) AS total_stars
                FROM votes
                WHERE answer_id = ?
                """,
                (answer_id,),
            ).fetchone()

            avg_rating = round(float(agg["avg_rating"] or 0), 1)
            rating_count = int(agg["rating_count"] or 0)
            total_stars = int(agg["total_stars"] or 0)

            conn.execute("UPDATE answers SET score = ? WHERE answer_id = ?", (total_stars, answer_id))
            conn.commit()
            cache_invalidate(self.db_path, (f"qdetail:{ans['question_id']}:", "search:"))
            return {
                "answer_id": answer_id,
                "avg_rating": avg_rating,
                "rating_count": rating_count,
                "user_rating": new_user_rating,
                "score": total_stars,
            }
        finally:
            conn.close()

    def cancel_vote(self, answer_id: int, user: dict[str, Any]) -> dict[str, Any]:
        conn = get_connection(self.db_path, transactional=True)
        try:
            ans = conn.execute(
                "SELECT answer_id, question_id FROM answers WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
            if not ans:
                raise ValidationError("Jawaban tidak ditemukan.", 404)

            existing = conn.execute(
                "SELECT vote_id FROM votes WHERE user_id = ? AND answer_id = ?",
                (user["user_id"], answer_id),
            ).fetchone()
            if not existing:
                raise ValidationError("Anda belum memberi rating pada jawaban ini.", 404)

            conn.execute("DELETE FROM votes WHERE vote_id = ?", (existing["vote_id"],))
            agg = conn.execute(
                """
                SELECT COALESCE(AVG(COALESCE(rating, CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END)), 0) AS avg_rating,
                       COUNT(*) AS rating_count,
                       COALESCE(SUM(COALESCE(rating, CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END)), 0) AS total_stars
                FROM votes
                WHERE answer_id = ?
                """,
                (answer_id,),
            ).fetchone()
            total_stars = int(agg["total_stars"] or 0)
            conn.execute("UPDATE answers SET score = ? WHERE answer_id = ?", (total_stars, answer_id))
            conn.commit()
            cache_invalidate(self.db_path, (f"qdetail:{ans['question_id']}:", "search:"))
            return {
                "answer_id": answer_id,
                "avg_rating": round(float(agg["avg_rating"] or 0), 1),
                "rating_count": int(agg["rating_count"] or 0),
                "user_rating": None,
                "score": total_stars,
            }
        finally:
            conn.close()


class AdminService:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    @staticmethod
    def _ensure_admin(user: dict[str, Any]) -> None:
        if user["role"] != "admin":
            raise ValidationError("Akses ditolak. Hanya Admin yang memiliki kewenangan ini.", 403)

    # --- UC-07: Kelola Akun Pengguna ---
    def list_users(
        self,
        admin: dict[str, Any],
        search: str = "",
        role: str = "all",
        status: str = "all",
    ) -> list[dict[str, Any]]:
        self._ensure_admin(admin)
        conn = get_connection(self.db_path)
        try:
            clauses = ["1=1"]
            params: list[Any] = []
            if search.strip():
                like = f"%{search.strip()}%"
                clauses.append("(LOWER(full_name) LIKE LOWER(?) OR LOWER(username) LIKE LOWER(?) OR LOWER(email) LIKE LOWER(?) OR LOWER(COALESCE(nim, '')) LIKE LOWER(?))")
                params.extend([like, like, like, like])
            if role and role != "all":
                clauses.append("role = ?")
                params.append(role)
            if status and status != "all":
                clauses.append("account_status = ?")
                params.append(status)

            rows = conn.execute(
                f"""
                SELECT user_id, username, full_name, nim, prodi, email, role, account_status, created_at
                FROM users
                WHERE {' AND '.join(clauses)}
                ORDER BY user_id ASC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def create_user(self, admin: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        self._ensure_admin(admin)
        full_name = (payload.get("full_name") or "").strip()
        username = (payload.get("username") or "").strip()
        email = (payload.get("email") or "").strip()
        nim = (payload.get("nim") or "").strip()
        prodi = (payload.get("prodi") or "Teknik Informatika").strip()
        role = (payload.get("role") or "mahasiswa").strip().lower()
        password = payload.get("password") or "saintek123"

        if not full_name or not username or not email:
            raise ValidationError("Nama lengkap, username, dan email kampus wajib diisi.", 400)
        if "@" not in email or "." not in email.split("@")[-1]:
            raise ValidationError("Format email tidak valid.", 400)
        if role not in ("mahasiswa", "dosen", "admin"):
            raise ValidationError("Role pengguna tidak valid.", 400)
        if len(password) < 6:
            raise ValidationError("Password minimal 6 karakter.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            if conn.execute("SELECT 1 FROM users WHERE LOWER(email) = LOWER(?)", (email,)).fetchone():
                raise ValidationError("Email sudah terdaftar.", 409)
            if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
                raise ValidationError("Username sudah terdaftar.", 409)
            if nim and conn.execute("SELECT 1 FROM users WHERE nim = ?", (nim,)).fetchone():
                raise ValidationError("NIM sudah terdaftar.", 409)

            new_user_id = conn.insert_returning(
                """
                INSERT INTO users (username, full_name, nim, prodi, email, password, role, account_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active')
                """,
                (username, full_name, nim or None, prodi, email, hash_password(password), role),
                "user_id",
            )
            conn.commit()
            cache_invalidate(self.db_path, ("stats",))
            row = conn.execute(
                "SELECT user_id, username, full_name, nim, prodi, email, role, account_status, created_at FROM users WHERE user_id = ?",
                (new_user_id,),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    def update_user(self, admin: dict[str, Any], target_user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        self._ensure_admin(admin)
        conn = get_connection(self.db_path, transactional=True)
        try:
            existing = conn.execute("SELECT * FROM users WHERE user_id = ?", (target_user_id,)).fetchone()
            if not existing:
                raise ValidationError("Akun pengguna tidak ditemukan.", 404)

            full_name = (payload.get("full_name") or existing["full_name"]).strip()
            email = (payload.get("email") or existing["email"]).strip()
            nim = (payload.get("nim") if payload.get("nim") is not None else (existing["nim"] or "")).strip()
            prodi = (payload.get("prodi") or existing["prodi"]).strip()
            role = (payload.get("role") or existing["role"]).strip().lower()
            account_status = (payload.get("account_status") or existing["account_status"]).strip().lower()

            if not full_name or not email:
                raise ValidationError("Nama dan email wajib diisi.", 400)
            if "@" not in email or "." not in email.split("@")[-1]:
                raise ValidationError("Format email tidak valid.", 400)
            if role not in ("mahasiswa", "dosen", "admin"):
                raise ValidationError("Role tidak valid.", 400)
            if account_status not in ("active", "nonaktif", "suspended", "deleted"):
                raise ValidationError("Status akun tidak valid.", 400)

            if target_user_id == admin["user_id"] and account_status != "active":
                raise ValidationError("Anda tidak dapat menonaktifkan akun Admin yang sedang digunakan.", 400)

            dup_email = conn.execute(
                "SELECT 1 FROM users WHERE LOWER(email) = LOWER(?) AND user_id != ?",
                (email, target_user_id),
            ).fetchone()
            if dup_email:
                raise ValidationError("Email sudah terdaftar.", 409)

            if nim:
                dup_nim = conn.execute(
                    "SELECT 1 FROM users WHERE nim = ? AND user_id != ?",
                    (nim, target_user_id),
                ).fetchone()
                if dup_nim:
                    raise ValidationError("NIM sudah terdaftar.", 409)

            conn.execute(
                """
                UPDATE users
                SET full_name = ?, email = ?, nim = ?, prodi = ?, role = ?, account_status = ?
                WHERE user_id = ?
                """,
                (full_name, email, nim or None, prodi, role, account_status, target_user_id),
            )

            if account_status in ("suspended", "nonaktif", "deleted"):
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (target_user_id,))
                if account_status == "suspended":
                    conn.execute(
                        "INSERT INTO moderations (admin_id, action, reason, notes) VALUES (?, 'suspend_user', ?, ?)",
                        (admin["user_id"], "Pelanggaran pedoman komunitas", f"Suspend akun user_id={target_user_id} ({existing['username']})"),
                    )

            conn.commit()
            cache_invalidate(self.db_path)
            row = conn.execute(
                "SELECT user_id, username, full_name, nim, prodi, email, role, account_status, created_at FROM users WHERE user_id = ?",
                (target_user_id,),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    def soft_delete_user(self, admin: dict[str, Any], target_user_id: int) -> dict[str, Any]:
        self._ensure_admin(admin)
        if target_user_id == admin["user_id"]:
            raise ValidationError("Anda tidak dapat menghapus akun Admin yang sedang aktif.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            existing = conn.execute("SELECT user_id, username FROM users WHERE user_id = ?", (target_user_id,)).fetchone()
            if not existing:
                raise ValidationError("Akun pengguna tidak ditemukan.", 404)

            conn.execute("UPDATE users SET account_status = 'deleted' WHERE user_id = ?", (target_user_id,))
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (target_user_id,))
            conn.commit()
            cache_invalidate(self.db_path)
            return {"message": f"Akun {existing['username']} telah dihapus dan sesi aktifnya diputus."}
        finally:
            conn.close()

    # --- UC-08: Moderasi Pertanyaan dan Jawaban ---
    def get_moderation_dashboard(self, admin: dict[str, Any]) -> dict[str, Any]:
        self._ensure_admin(admin)
        conn = get_connection(self.db_path)
        try:
            pending_reports = conn.execute(
                """
                SELECT
                    r.report_id,
                    r.reporter_id,
                    ru.full_name AS reporter_name,
                    ru.username AS reporter_username,
                    r.question_id,
                    r.answer_id,
                    r.reason,
                    r.status,
                    r.created_at,
                    CASE WHEN r.question_id IS NOT NULL THEN 'question' ELSE 'answer' END AS content_type,
                    COALESCE(q.title, pq.title) AS question_title,
                    COALESCE(q.description, a.answer_text) AS content_body,
                    COALESCE(q.image_url, a.image_url) AS image_url,
                    COALESCE(q.user_id, a.user_id) AS author_id,
                    COALESCE(qu.full_name, au.full_name) AS author_name,
                    COALESCE(qu.username, au.username) AS author_username,
                    COALESCE(qu.account_status, au.account_status) AS author_status,
                    COALESCE(q.is_hidden, a.is_hidden) AS is_hidden
                FROM reports r
                JOIN users ru ON ru.user_id = r.reporter_id
                LEFT JOIN questions q ON q.question_id = r.question_id
                LEFT JOIN users qu ON qu.user_id = q.user_id
                LEFT JOIN answers a ON a.answer_id = r.answer_id
                LEFT JOIN questions pq ON pq.question_id = a.question_id
                LEFT JOIN users au ON au.user_id = a.user_id
                WHERE r.status = 'pending'
                ORDER BY r.created_at DESC
                """
            ).fetchall()

            public_questions = conn.execute(
                """
                SELECT q.question_id, q.title, q.description, q.status, q.is_hidden, q.edited_by_admin, q.created_at,
                       u.user_id AS author_id, u.full_name AS author_name, u.username AS author_username, u.account_status AS author_status,
                       c.category_name
                FROM questions q
                JOIN users u ON u.user_id = q.user_id
                JOIN categories c ON c.category_id = q.category_id
                ORDER BY q.created_at DESC
                LIMIT 50
                """
            ).fetchall()

            public_answers = conn.execute(
                """
                SELECT a.answer_id, a.question_id, a.answer_text, a.score, a.is_hidden, a.edited_by_admin, a.created_at,
                       q.title AS question_title,
                       u.user_id AS author_id, u.full_name AS author_name, u.username AS author_username, u.account_status AS author_status
                FROM answers a
                JOIN questions q ON q.question_id = a.question_id
                JOIN users u ON u.user_id = a.user_id
                ORDER BY a.created_at DESC
                LIMIT 50
                """
            ).fetchall()

            logs = conn.execute(
                """
                SELECT m.*, u.full_name AS admin_name, q.title AS question_title
                FROM moderations m
                JOIN users u ON u.user_id = m.admin_id
                LEFT JOIN questions q ON q.question_id = m.question_id
                ORDER BY m.moderation_id DESC
                LIMIT 50
                """
            ).fetchall()

            return {
                "reports": [dict(r) for r in pending_reports],
                "public_questions": [dict(q) for q in public_questions],
                "public_answers": [dict(a) for a in public_answers],
                "logs": [dict(l) for l in logs],
            }
        finally:
            conn.close()

    def moderate_content(self, admin: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        self._ensure_admin(admin)
        action = (payload.get("action") or "").strip()
        content_type = (payload.get("content_type") or "").strip()
        content_id = payload.get("content_id")
        reason = (payload.get("reason") or "").strip()
        new_title = payload.get("new_title")
        new_body = payload.get("new_body")
        report_id = payload.get("report_id")

        if action not in ("delete", "edit", "approve"):
            raise ValidationError("Aksi moderasi tidak valid.", 400)
        if content_type not in ("question", "answer"):
            raise ValidationError("Tipe konten tidak valid.", 400)
        if not content_id:
            raise ValidationError("ID konten wajib disertakan.", 400)
        if action == "delete" and not reason:
            raise ValidationError("Pilih alasan pelanggaran sebelum menghapus konten.", 400)

        conn = get_connection(self.db_path, transactional=True)
        try:
            q_id = int(content_id) if content_type == "question" else None
            a_id = int(content_id) if content_type == "answer" else None
            author_id: int | None = None

            if content_type == "question":
                row = conn.execute("SELECT question_id, user_id, title, description FROM questions WHERE question_id = ?", (q_id,)).fetchone()
                if not row:
                    raise ValidationError("Pertanyaan tidak ditemukan.", 404)
                author_id = row["user_id"]

                if action == "delete":
                    conn.execute("UPDATE questions SET is_hidden = 1 WHERE question_id = ?", (q_id,))
                    conn.execute(
                        "INSERT INTO notifications (user_id, message, question_id) VALUES (?, ?, ?)",
                        (author_id, f"Pertanyaan Anda \"{row['title'][:50]}\" dihapus oleh Admin. Alasan: {reason}", q_id),
                    )
                elif action == "edit":
                    updated_title = (new_title if new_title is not None else row["title"]).strip()
                    updated_body = (new_body if new_body is not None else row["description"]).strip()
                    if not updated_title or not updated_body:
                        raise ValidationError("Judul dan isi pertanyaan hasil suntingan tidak boleh kosong.", 400)
                    conn.execute(
                        "UPDATE questions SET title = ?, description = ?, edited_by_admin = 1 WHERE question_id = ?",
                        (updated_title, updated_body, q_id),
                    )
                    conn.execute(
                        "INSERT INTO notifications (user_id, message, question_id) VALUES (?, ?, ?)",
                        (author_id, f"Pertanyaan Anda \"{updated_title[:50]}\" telah disunting oleh Admin agar sesuai pedoman komunitas.", q_id),
                    )
                elif action == "approve":
                    conn.execute("UPDATE questions SET is_hidden = 0 WHERE question_id = ?", (q_id,))
            else:
                row = conn.execute("SELECT answer_id, question_id, user_id, answer_text FROM answers WHERE answer_id = ?", (a_id,)).fetchone()
                if not row:
                    raise ValidationError("Jawaban tidak ditemukan.", 404)
                author_id = row["user_id"]

                if action == "delete":
                    conn.execute("UPDATE answers SET is_hidden = 1 WHERE answer_id = ?", (a_id,))
                    conn.execute(
                        "INSERT INTO notifications (user_id, message, question_id) VALUES (?, ?, ?)",
                        (author_id, f"Jawaban Anda dihapus oleh Admin karena melanggar aturan. Alasan: {reason}", row["question_id"]),
                    )
                elif action == "edit":
                    updated_body = (new_body if new_body is not None else row["answer_text"]).strip()
                    if not updated_body:
                        raise ValidationError("Isi jawaban hasil suntingan tidak boleh kosong.", 400)
                    conn.execute(
                        "UPDATE answers SET answer_text = ?, edited_by_admin = 1 WHERE answer_id = ?",
                        (updated_body, a_id),
                    )
                    conn.execute(
                        "INSERT INTO notifications (user_id, message, question_id) VALUES (?, ?, ?)",
                        (author_id, "Jawaban Anda telah disunting oleh Admin (Edited by Admin) agar sesuai pedoman komunitas.", row["question_id"]),
                    )
                elif action == "approve":
                    conn.execute("UPDATE answers SET is_hidden = 0 WHERE answer_id = ?", (a_id,))

            if report_id:
                conn.execute("UPDATE reports SET status = 'resolved' WHERE report_id = ?", (report_id,))
            elif content_type == "question":
                conn.execute("UPDATE reports SET status = 'resolved' WHERE question_id = ?", (q_id,))
            else:
                conn.execute("UPDATE reports SET status = 'resolved' WHERE answer_id = ?", (a_id,))

            log_reason = reason or ("Konten dinyatakan aman" if action == "approve" else "Penyuntingan konten oleh Admin")
            conn.execute(
                """
                INSERT INTO moderations (admin_id, question_id, answer_id, action, reason, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (admin["user_id"], q_id, a_id, action, log_reason, f"Moderasi {content_type} #{content_id}"),
            )
            conn.commit()
            cache_invalidate(self.db_path)
            return {"message": "Tindakan moderasi berhasil diproses.", "author_id": author_id}
        finally:
            conn.close()
