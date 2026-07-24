import secrets
from typing import Any

import httpx

from .keys import ApiKeyRecord, _utc_now, hash_api_key


class ConvexApiKeyStore:
    def __init__(self, convex_url: str, service_secret: str):
        self.convex_url = convex_url.rstrip("/")
        self.service_secret = service_secret

    def create_key(self, name: str) -> tuple[str, ApiKeyRecord]:
        raw_key = f"rxpdf_{secrets.token_urlsafe(32)}"
        record = self._mutation(
            "apiKeys:create",
            {
                "name": name,
                "keyHash": hash_api_key(raw_key),
                "keyPrefix": raw_key[:14],
                "createdAt": _utc_now(),
            },
        )
        return raw_key, self._record(record)

    def authenticate(self, api_key: str) -> ApiKeyRecord | None:
        record = self._mutation(
            "apiKeys:authenticateByHash",
            {
                "keyHash": hash_api_key(api_key),
                "usedAt": _utc_now(),
            },
        )
        return self._record(record) if record else None

    def list_keys(self) -> list[ApiKeyRecord]:
        records = self._query("apiKeys:list", {})
        return [self._record(record) for record in records]

    def set_enabled(self, key_id: str, enabled: bool) -> ApiKeyRecord:
        record = self._mutation(
            "apiKeys:setEnabled",
            {
                "id": key_id,
                "enabled": enabled,
                "updatedAt": _utc_now(),
            },
        )
        return self._record(record)

    def record_usage(
        self,
        api_key_record: ApiKeyRecord,
        *,
        source_url: str | None,
        page_count: int | None,
        image_count: int | None,
        characters: int | None,
        ok: bool,
        error: str | None = None,
    ) -> None:
        self._mutation(
            "apiKeys:recordUsage",
            {
                "apiKeyId": api_key_record.id,
                "keyPrefix": api_key_record.key_prefix,
                "eventType": "extract",
                "ok": ok,
                "sourceUrl": source_url,
                "pageCount": page_count,
                "imageCount": image_count,
                "characters": characters,
                "error": error,
                "createdAt": _utc_now(),
            },
        )

    def recent_usage(self) -> list[dict[str, Any]]:
        return self._query("apiKeys:recentUsage", {})

    def upsert_config(self, config: dict[str, Any]) -> None:
        self._mutation("serviceConfig:upsert", config)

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
    def _record(record: dict[str, Any]) -> ApiKeyRecord:
        return ApiKeyRecord(
            id=str(record["id"]),
            name=record["name"],
            key_prefix=record["key_prefix"],
            enabled=bool(record["enabled"]),
            created_at=record["created_at"],
            last_used_at=record.get("last_used_at"),
            disabled_at=record.get("disabled_at"),
            total_calls=record.get("total_calls", 0),
            successful_calls=record.get("successful_calls", 0),
            failed_calls=record.get("failed_calls", 0),
        )
