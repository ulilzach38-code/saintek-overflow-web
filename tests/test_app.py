"""
Automated integration tests for Saintek Overflow (FR-01 through FR-10).
Tests Database, Services, and Controllers end-to-end against a temporary SQLite database.
"""

import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from controllers import AdminController, AuthController, QuestionController, SearchController
from database import init_db, load_dotenv, translate_qmarks_to_percent_s
from services import ValidationError


class SaintekOverflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_saintek.db")
        init_db(self.db_path)
        self.auth = AuthController(self.db_path)
        self.search = SearchController(self.db_path)
        self.questions = QuestionController(self.db_path)
        self.admin = AdminController(self.db_path)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_fr01_login_and_suspended_rejection(self):
        # Wrong password -> ValidationError(401)
        with self.assertRaises(ValidationError) as ctx:
            self.auth.login({"identifier": "ulil.ahmad", "password": "wrong"})
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn("salah", ctx.exception.message.lower())

        # Suspended account -> ValidationError(403)
        with self.assertRaises(ValidationError) as ctx2:
            self.auth.login({"identifier": "budi.nonaktif", "password": "mahasiswa123"})
        self.assertEqual(ctx2.exception.status_code, 403)
        self.assertIn("suspended", ctx2.exception.message.lower())

        # Valid login via email
        res = self.auth.login({"identifier": "ulil@saintek.uinjkt.ac.id", "password": "mahasiswa123"})
        self.assertEqual(res["user"]["role"], "mahasiswa")
        self.assertIsNotNone(self.auth.current_user(res["token"]))

    def test_updated_demo_account_roles_and_passwords(self):
        for username in ("nafisyatul.az", "hanif.ihsan"):
            user = self.auth.login({"identifier": username, "password": "mahasiswa123"})["user"]
            self.assertEqual(user["role"], "mahasiswa")
            with self.assertRaises(ValidationError):
                self.auth.login({"identifier": username, "password": "tutor123"})

        dosen = self.auth.login({"identifier": "dewi.khairani", "password": "dosen123"})["user"]
        self.assertEqual(dosen["role"], "dosen")
        with self.assertRaises(ValidationError):
            self.auth.login({"identifier": "dewi.khairani", "password": "tutor123"})

    def test_student_earns_tutor_achievement_badge_by_answers_and_ratings(self):
        student = self.auth.login({"identifier": "nafisyatul.az", "password": "mahasiswa123"})["user"]
        rater = self.auth.login({"identifier": "ulil.ahmad", "password": "mahasiswa123"})["user"]

        conn = __import__("database").get_connection(self.db_path, transactional=True)
        try:
            answer_ids = []
            for index in range(10):
                answer_id = conn.insert_returning(
                    "INSERT INTO answers (question_id, user_id, answer_text) VALUES (?, ?, ?)",
                    (1, student["user_id"], f"Penjelasan akademik yang cukup lengkap nomor {index + 1}."),
                    "answer_id",
                )
                answer_ids.append(answer_id)
            conn.commit()
        finally:
            conn.close()

        for answer_id in answer_ids[:4]:
            self.questions.vote(answer_id, rater, {"rating": 5})
        activity = self.questions.profile_activity(student)
        self.assertFalse(activity["achievement"]["has_tutor_badge"])

        self.questions.vote(answer_ids[4], rater, {"rating": 5})
        activity = self.questions.profile_activity(student)
        self.assertTrue(activity["achievement"]["has_tutor_badge"])
        self.assertEqual(activity["achievement"]["answer_count"], 10)
        self.assertEqual(activity["achievement"]["rating_count"], 5)
        self.assertEqual(activity["achievement"]["avg_rating"], 5.0)

    def test_sqlite_migrates_existing_user_role_constraint(self):
        legacy_db_path = os.path.join(self.tmp_dir.name, "legacy_saintek.db")
        conn = sqlite3.connect(legacy_db_path)
        conn.execute(
            """
            CREATE TABLE users_legacy (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                nim TEXT UNIQUE,
                prodi TEXT NOT NULL DEFAULT 'Teknik Informatika',
                email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('mahasiswa', 'tutor', 'admin')),
                account_status TEXT NOT NULL DEFAULT 'active'
                    CHECK(account_status IN ('active', 'nonaktif', 'suspended', 'deleted')),
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            )
            """
        )
        conn.execute(
            "INSERT INTO users_legacy (username, full_name, email, password, role) VALUES "
            "('old.user', 'Old User', 'old@example.com', 'hash', 'mahasiswa')"
        )
        conn.execute("ALTER TABLE users_legacy RENAME TO users")
        conn.execute(
            "CREATE TABLE sessions (token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(user_id))"
        )
        conn.execute("INSERT INTO sessions (token, user_id) VALUES ('legacy-token', 1)")
        conn.commit()
        conn.close()

        init_db(legacy_db_path)
        conn = sqlite3.connect(legacy_db_path)
        conn.execute("UPDATE users SET role = 'dosen' WHERE username = 'old.user'")
        conn.commit()
        role = conn.execute("SELECT role FROM users WHERE username = 'old.user'").fetchone()[0]
        foreign_key_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        conn.close()
        self.assertEqual(role, "dosen")
        conn.execute("UPDATE users SET role = 'mahasiswa' WHERE username = 'old.user'")
        conn.commit()
        self.assertEqual(conn.execute("SELECT role FROM users WHERE username = 'old.user'").fetchone()[0], "mahasiswa")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE users SET role = 'tutor' WHERE username = 'old.user'")
        self.assertEqual(foreign_key_violations, [])

    def test_fr02_fr03_fr06_fr07_question_answer_vote_lifecycle(self):
        mhs = self.auth.login({"identifier": "ulil.ahmad", "password": "mahasiswa123"})["user"]
        tutor = self.auth.login({"identifier": "dewi.khairani", "password": "dosen123"})["user"]

        # FR-07: Validation error on empty fields
        with self.assertRaises(ValidationError) as ctx:
            self.questions.create(mhs, {"title": "", "description": "", "category_id": 1})
        self.assertEqual(ctx.exception.status_code, 400)

        # FR-02: Create question with optional image attachment
        sample_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        with self.assertRaises(ValidationError):
            self.questions.create(
                mhs,
                {
                    "title": "Pertanyaan dengan gambar tidak valid",
                    "description": "Format SVG tidak boleh diterima karena keamanan.",
                    "category_id": 2,
                    "image_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
                },
            )

        q = self.questions.create(
            mhs,
            {
                "title": "Bagaimana menentukan energi tingkat dasar pada sumur potensial tak hingga?",
                "description": "Saya ingin memahami penurunan fungsi gelombang dan syarat batas pada Fisika Kuantum dasar.",
                "tags": "fisika,kuantum,gelombang",
                "category_name": "Fisika Kuantum",
                "image_url": sample_png,
            },
        )
        self.assertEqual(q["status"], "Open")
        self.assertEqual(q["category_name"], "Fisika Kuantum")
        self.assertEqual(q["image_url"], sample_png)
        qid = q["question_id"]

        uncategorized = self.questions.create(
            mhs,
            {
                "title": "Bagaimana memahami konsep integral lipat dua?",
                "description": "Saya ingin memahami cara menentukan batas integral pada daerah yang tidak beraturan.",
            },
        )
        self.assertEqual(uncategorized["category_name"], "Umum")

        # FR-07: Empty/short answer rejected
        with self.assertRaises(ValidationError):
            self.questions.answer(qid, tutor, {"answer_text": "ok"})

        # FR-03: Submit answer with image attachment -> transitions Open -> Answered
        ans = self.questions.answer(
            qid,
            tutor,
            {
                "answer_text": "Syarat batas psi(0)=0 dan psi(L)=0 menghasilkan bilangan kuantum n=1,2,3 sehingga energi terkuantisasi.",
                "image_url": sample_png,
            },
        )
        aid = ans["answer_id"]
        self.assertEqual(ans["image_url"], sample_png)

        detail = self.questions.detail(qid, mhs)
        self.assertEqual(detail["status"], "Answered")
        self.assertEqual(detail["image_url"], sample_png)
        self.assertEqual(detail["answers"][0]["image_url"], sample_png)

        # FR-06: Star rating (1-5 stars), toggle cancel, and update rating
        with self.assertRaises(ValidationError):
            self.questions.vote(aid, mhs, {"rating": 6})

        v1 = self.questions.vote(aid, mhs, {"rating": 5})
        self.assertEqual(v1["avg_rating"], 5.0)
        self.assertEqual(v1["rating_count"], 1)
        self.assertEqual(v1["user_rating"], 5)

        # Click same star again -> cancels rating
        v2 = self.questions.vote(aid, mhs, {"rating": 5})
        self.assertEqual(v2["avg_rating"], 0.0)
        self.assertEqual(v2["rating_count"], 0)
        self.assertIsNone(v2["user_rating"])

        # Give 4 stars
        v3 = self.questions.vote(aid, mhs, {"rating": 4})
        self.assertEqual(v3["avg_rating"], 4.0)
        self.assertEqual(v3["rating_count"], 1)
        self.assertEqual(v3["user_rating"], 4)

        mhs_activity = self.questions.profile_activity(mhs)
        self.assertIn(qid, [item["question_id"] for item in mhs_activity["questions"]])
        self.assertIn(
            (aid, 4),
            [(item["answer_id"], item["rating"]) for item in mhs_activity["ratings"]],
        )
        self.assertNotIn(aid, [item["answer_id"] for item in mhs_activity["answers"]])
        cancelled_rating = self.questions.cancel_rating(aid, mhs)
        self.assertIsNone(cancelled_rating["user_rating"])
        self.assertEqual(cancelled_rating["rating_count"], 0)
        self.assertNotIn(
            aid,
            [item["answer_id"] for item in self.questions.profile_activity(mhs)["ratings"]],
        )

        tutor_activity = self.questions.profile_activity(tutor)
        self.assertIn(aid, [item["answer_id"] for item in tutor_activity["answers"]])
        self.assertIn("achievement", tutor_activity)
        self.assertFalse(tutor_activity["achievement"]["has_tutor_badge"])

        # Mark Resolved
        resolved = self.questions.resolve(qid, tutor, {"answer_id": aid})
        self.assertEqual(resolved["status"], "Resolved")

        with self.assertRaises(ValidationError) as not_owner:
            self.questions.delete_answer(aid, mhs)
        self.assertEqual(not_owner.exception.status_code, 403)

        with self.assertRaises(ValidationError) as not_question_owner:
            self.questions.delete_question(qid, tutor)
        self.assertEqual(not_question_owner.exception.status_code, 403)

        self.questions.vote(aid, mhs, {"rating": 4})
        deleted_answer = self.questions.delete_answer(aid, tutor)
        self.assertIn("dihapus", deleted_answer["message"].lower())
        cancelled_hidden_rating = self.questions.cancel_rating(aid, mhs)
        self.assertEqual(cancelled_hidden_rating["rating_count"], 0)
        reopened = self.questions.detail(qid, mhs)
        self.assertEqual(reopened["status"], "Open")
        self.assertEqual(reopened["answers"], [])

        deleted_question = self.questions.delete_question(qid, mhs)
        self.assertIn("dihapus", deleted_question["message"].lower())
        with self.assertRaises(ValidationError):
            self.questions.detail(qid, mhs)
        self.assertNotIn(
            qid,
            [item["question_id"] for item in self.questions.profile_activity(mhs)["questions"]],
        )
        self.assertNotIn(
            aid,
            [item["answer_id"] for item in self.questions.profile_activity(tutor)["answers"]],
        )

    def test_fr04_fr08_search(self):
        # FR-08: Reject empty or < 3 chars search action
        with self.assertRaises(ValidationError) as ctx:
            self.search.request_search({"keyword": ["ab"], "search_action": ["1"]})
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("minimal 3 karakter", ctx.exception.message)

        # FR-04: Relevant full-text search
        data = self.search.request_search({"keyword": ["integral parsial"], "search_action": ["1"]})
        self.assertGreaterEqual(data["total"], 1)
        self.assertIn("integral parsial", data["items"][0]["title"].lower())

        # FR-08: Empty search result message
        empty = self.search.request_search({"keyword": ["kuantumrelativitasxyz"], "search_action": ["1"]})
        self.assertEqual(empty["total"], 0)
        self.assertIn("tidak ditemukan", empty["empty_message"].lower())

    def test_fr09_fr10_admin_users_and_moderation(self):
        admin_user = self.auth.login({"identifier": "admin.saintek", "password": "admin123"})["user"]
        mhs_user = self.auth.login({"identifier": "ulil.ahmad", "password": "mahasiswa123"})["user"]

        # Non-admin rejected
        with self.assertRaises(ValidationError) as ctx:
            self.admin.list_users(mhs_user, {})
        self.assertEqual(ctx.exception.status_code, 403)

        # FR-09: Create new user + duplicate validation
        created = self.admin.create_user(
            admin_user,
            {
                "full_name": "Rina Mahasiswa",
                "username": "rina.ti",
                "email": "rina.ti@saintek.uinjkt.ac.id",
                "nim": "1251420999",
                "prodi": "Teknik Informatika",
                "role": "mahasiswa",
                "password": "password123",
            },
        )
        new_uid = created["user_id"]

        with self.assertRaises(ValidationError) as dup_ctx:
            self.admin.create_user(
                admin_user,
                {
                    "full_name": "Rina 2",
                    "username": "rina2.ti",
                    "email": "rina.ti@saintek.uinjkt.ac.id",
                    "nim": "1251420998",
                    "role": "mahasiswa",
                    "password": "password123",
                },
            )
        self.assertEqual(dup_ctx.exception.status_code, 409)
        self.assertIn("Email sudah terdaftar", dup_ctx.exception.message)

        # Login as new user, then soft-delete by Admin -> session immediately invalidated
        new_user_token = self.auth.login({"identifier": "rina.ti", "password": "password123"})["token"]
        self.admin.delete_user(admin_user, new_uid)
        self.assertIsNone(self.auth.current_user(new_user_token))

        # FR-10: Moderation dashboard & edit/delete content
        mod_dash = self.admin.moderation_dashboard(admin_user)
        self.assertGreaterEqual(len(mod_dash["reports"]), 1)

        spam_report = mod_dash["reports"][0]
        self.admin.moderate_content(
            admin_user,
            {
                "action": "delete",
                "content_type": spam_report["content_type"],
                "content_id": spam_report["question_id"],
                "report_id": spam_report["report_id"],
                "reason": "Spam / Promosi Komersial",
            },
        )

        # Verify hidden question is no longer returned in public detail
        with self.assertRaises(ValidationError) as q_ctx:
            self.questions.detail(spam_report["question_id"], mhs_user)
        self.assertEqual(q_ctx.exception.status_code, 404)

    def test_supabase_sql_translator_and_dotenv(self):
        sql = "SELECT * FROM questions WHERE status = ? AND title LIKE '?' AND user_id = ?"
        translated = translate_qmarks_to_percent_s(sql)
        self.assertEqual(
            translated,
            "SELECT * FROM questions WHERE status = %s AND title LIKE '?' AND user_id = %s",
        )

        env_file = os.path.join(self.tmp_dir.name, ".env.test")
        with open(env_file, "w", encoding="utf-8") as f:
            f.write("# comment\nSAINTEK_TEST_VAR=postgresql://user:pass@host:6543/postgres\n")
        os.environ.pop("SAINTEK_TEST_VAR", None)
        load_dotenv(env_file)
        self.assertEqual(os.environ.get("SAINTEK_TEST_VAR"), "postgresql://user:pass@host:6543/postgres")
        os.environ.pop("SAINTEK_TEST_VAR", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
