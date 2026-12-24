"""
Controller layer for Saintek Overflow.
Mirrors the Sequence Diagram architecture (SearchController, AuthController, etc.)
by validating HTTP inputs and delegating to services.
"""

from typing import Any

from database import DB_PATH, UnifiedConnection
from services import (
    AdminService,
    AuthService,
    PencarianService,
    QuestionService,
    ValidationError,
    VoteService,
)


class SearchController:
    """Handles Full-Text Search requests (FR-04, FR-08)."""

    def __init__(self, db_path: str = DB_PATH):
        self.pencarian_service = PencarianService(db_path)

    def request_search(
        self,
        query_params: dict[str, list[str]],
        conn: UnifiedConnection | None = None,
    ) -> dict[str, Any]:
        keyword = (query_params.get("keyword") or [""])[0]
        raw_cat = (query_params.get("category_id") or [""])[0]
        is_search_action = (query_params.get("search_action") or ["0"])[0] == "1"
        tag_filter = (query_params.get("tag") or [""])[0]

        category_id = None
        if raw_cat and raw_cat != "all":
            try:
                category_id = int(raw_cat)
            except ValueError as exc:
                raise ValidationError("Kategori filter tidak valid.", 400) from exc

        return self.pencarian_service.execute_search(
            keyword=keyword,
            category_id=category_id,
            is_search_action=is_search_action,
            tag_filter=tag_filter,
            conn=conn,
        )


class AuthController:
    def __init__(self, db_path: str = DB_PATH):
        self.auth_service = AuthService(db_path)

    def login(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.auth_service.login(body.get("identifier", ""), body.get("password", ""))

    def register(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.auth_service.register(body)

    def current_user(self, token: str | None, conn: UnifiedConnection | None = None) -> dict[str, Any] | None:
        return self.auth_service.get_user_by_token(token, conn=conn)

    def logout(self, token: str | None) -> dict[str, str]:
        self.auth_service.logout(token)
        return {"message": "Berhasil logout."}

    def notifications(self, user: dict[str, Any], conn: UnifiedConnection | None = None) -> list[dict[str, Any]]:
        return self.auth_service.get_notifications(user["user_id"], conn=conn)

    def mark_notifications_read(self, user: dict[str, Any]) -> dict[str, str]:
        self.auth_service.mark_notifications_read(user["user_id"])
        return {"message": "Notifikasi ditandai sudah dibaca."}


class QuestionController:
    def __init__(self, db_path: str = DB_PATH):
        self.question_service = QuestionService(db_path)
        self.vote_service = VoteService(db_path)

    def categories(self, conn: UnifiedConnection | None = None) -> list[dict[str, Any]]:
        return self.question_service.list_categories(conn=conn)

    def stats(self, conn: UnifiedConnection | None = None) -> dict[str, int]:
        return self.question_service.get_stats(conn=conn)

    def create(self, user: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.question_service.create_question(user, body)

    def detail(self, question_id: int, user: dict[str, Any] | None) -> dict[str, Any]:
        return self.question_service.get_question_detail(question_id, current_user=user)

    def profile_activity(self, user: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        return self.question_service.get_user_activity(int(user["user_id"]))

    def delete_question(self, question_id: int, user: dict[str, Any]) -> dict[str, str]:
        return self.question_service.delete_user_question(question_id, user)

    def delete_answer(self, answer_id: int, user: dict[str, Any]) -> dict[str, str]:
        return self.question_service.delete_user_answer(answer_id, user)

    def answer(self, question_id: int, user: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.question_service.create_answer(question_id, user, body)

    def comment_answer(self, answer_id: int, user: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.question_service.create_answer_comment(answer_id, user, body)

    def resolve(self, question_id: int, user: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        answer_id = body.get("answer_id")
        return self.question_service.resolve_question(question_id, user, answer_id=answer_id)

    def confirm_best_answer(self, answer_id: int, user: dict[str, Any]) -> dict[str, Any]:
        return self.question_service.confirm_best_answer(answer_id, user)

    def revoke_best_answer(self, answer_id: int, user: dict[str, Any]) -> dict[str, Any]:
        return self.question_service.revoke_best_answer(answer_id, user)

    def vote(self, answer_id: int, user: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.vote_service.toggle_vote(answer_id, user, body)

    def cancel_rating(self, answer_id: int, user: dict[str, Any]) -> dict[str, Any]:
        return self.vote_service.cancel_vote(answer_id, user)

    def report(self, user: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.question_service.report_content(user, body)


class AdminController:
    def __init__(self, db_path: str = DB_PATH):
        self.admin_service = AdminService(db_path)

    def list_users(self, admin: dict[str, Any], query_params: dict[str, list[str]]) -> list[dict[str, Any]]:
        search = (query_params.get("search") or [""])[0]
        role = (query_params.get("role") or ["all"])[0]
        status = (query_params.get("status") or ["all"])[0]
        return self.admin_service.list_users(admin, search=search, role=role, status=status)

    def create_user(self, admin: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.admin_service.create_user(admin, body)

    def update_user(self, admin: dict[str, Any], user_id: int, body: dict[str, Any]) -> dict[str, Any]:
        return self.admin_service.update_user(admin, user_id, body)

    def delete_user(self, admin: dict[str, Any], user_id: int) -> dict[str, Any]:
        return self.admin_service.soft_delete_user(admin, user_id)

    def moderation_dashboard(self, admin: dict[str, Any]) -> dict[str, Any]:
        return self.admin_service.get_moderation_dashboard(admin)

    def moderate_content(self, admin: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        return self.admin_service.moderate_content(admin, body)
