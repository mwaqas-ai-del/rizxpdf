from typing import Any

import httpx

from .portal_auth import hash_password, hash_token, new_session_token, normalize_email, utc_after, utc_now, verify_password


class PortalAuthError(Exception):
    pass


class PortalNotApprovedError(Exception):
    pass


class ConvexPortalStore:
    def __init__(self, convex_url: str, service_secret: str):
        self.convex_url = convex_url.rstrip("/")
        self.service_secret = service_secret

    def ensure_admin(self, email: str, password: str) -> dict[str, Any]:
        password_hash, password_salt = hash_password(password)
        return self._mutation(
            "portalUsers:ensureAdmin",
            {
                "email": normalize_email(email),
                "passwordHash": password_hash,
                "passwordSalt": password_salt,
                "fullName": "RizXPDF Administrator",
                "company": "Innovative Software Solution",
                "purpose": "Own and approve RizXPDF portal access",
                "now": utc_now(),
            },
        )

    def register(self, *, email: str, password: str, full_name: str, company: str, purpose: str) -> dict[str, Any]:
        password_hash, password_salt = hash_password(password)
        return self._mutation(
            "portalUsers:register",
            {
                "email": normalize_email(email),
                "passwordHash": password_hash,
                "passwordSalt": password_salt,
                "fullName": full_name.strip(),
                "company": company.strip(),
                "purpose": purpose.strip(),
                "now": utc_now(),
            },
        )

    def login(self, email: str, password: str, *, session_days: int) -> tuple[str, dict[str, Any]]:
        record = self._query("portalUsers:getByEmail", {"email": normalize_email(email)})
        if record is None:
            raise PortalAuthError("Invalid email or password")
        if not verify_password(password, record["password_hash"], record["password_salt"]):
            raise PortalAuthError("Invalid email or password")
        if record["status"] != "approved":
            raise PortalNotApprovedError("Your account is waiting for admin approval")
        token = new_session_token()
        self._mutation(
            "portalUsers:createSession",
            {
                "userId": record["id"],
                "tokenHash": hash_token(token),
                "createdAt": utc_now(),
                "expiresAt": utc_after(days=session_days),
            },
        )
        return token, self._public_user(record)

    def authenticate_session(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        return self._mutation(
            "portalUsers:authenticateSession",
            {
                "tokenHash": hash_token(token),
                "now": utc_now(),
            },
        )

    def logout(self, token: str | None) -> None:
        if not token:
            return
        self._mutation("portalUsers:revokeSession", {"tokenHash": hash_token(token), "now": utc_now()})

    def list_users(self) -> list[dict[str, Any]]:
        return self._query("portalUsers:list", {})

    def list_pending(self) -> list[dict[str, Any]]:
        return self._query("portalUsers:listPending", {})

    def approve(self, user_id: str, admin_id: str) -> dict[str, Any]:
        return self._mutation("portalUsers:approve", {"id": user_id, "adminId": admin_id, "now": utc_now()})

    def reject(self, user_id: str) -> dict[str, Any]:
        return self._mutation("portalUsers:reject", {"id": user_id, "now": utc_now()})

    def forgot_password(self, email: str) -> dict[str, Any]:
        reset_token = f"rxreset_{new_session_token()}"
        result = self._mutation(
            "portalUsers:setResetToken",
            {
                "email": normalize_email(email),
                "resetTokenHash": hash_token(reset_token),
                "resetTokenExpiresAt": utc_after(minutes=30),
            },
        )
        return {"ok": True, "reset_token": reset_token if result.get("found") else None}

    def reset_password(self, token: str, password: str) -> dict[str, Any]:
        password_hash, password_salt = hash_password(password)
        return self._mutation(
            "portalUsers:resetPassword",
            {
                "resetTokenHash": hash_token(token),
                "passwordHash": password_hash,
                "passwordSalt": password_salt,
                "now": utc_now(),
            },
        )

    def _query(self, path: str, args: dict[str, Any]) -> Any:
        return self._call("query", path, args)

    def _mutation(self, path: str, args: dict[str, Any]) -> Any:
        return self._call("mutation", path, args)

    def _call(self, function_type: str, path: str, args: dict[str, Any]) -> Any:
        payload = {
            "path": path,
            "args": {"serviceSecret": self.service_secret, **args},
            "format": "json",
        }
        response = httpx.post(
            f"{self.convex_url}/api/{function_type}",
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=20,
        )
        response.raise_for_status()
        body = response.json()
        if body.get("status") != "success":
            raise RuntimeError(body.get("errorMessage", "Convex function failed"))
        return body.get("value")

    @staticmethod
    def _public_user(record: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in record.items() if key not in {"password_hash", "password_salt"}}
