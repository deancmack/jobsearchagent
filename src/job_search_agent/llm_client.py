from __future__ import annotations

import json
import os
from typing import Any

from job_search_agent.rlm_supabase_workflow import LLMCompletionClient


class EchoLLMCompletionClient:
    def complete(
        self,
        *,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 8096,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        stage = (metadata or {}).get("stage", "unknown")
        if stage == "scorecard":
            return (
                "SCORECARD\n"
                "Interview Probability: 72\n"
                "Offer Probability If Interviewed: 41\n"
                "Long-Term Compensation Trajectory: 8\n"
                "Strategic Career Value: 7\n"
                "Fit With Background: 7\n"
                "Real Skill Mismatch Severity: 3\n"
            )
        return f"{stage.upper()}\n- Placeholder response\nConfidence: 0.71\n"


class OpenAIResponsesLLMClient(LLMCompletionClient):
    """
    OpenAI Responses API client via the official SDK for better request compatibility.
    """

    def __init__(self, *, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4.1")
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is required for OpenAIResponsesLLMClient")
        try:
            from openai import OpenAI  # type: ignore
        except ImportError as exc:
            raise RuntimeError("openai package is required for OpenAIResponsesLLMClient") from exc
        self.client = OpenAI(api_key=self.api_key)

    def complete(
        self,
        *,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 8096,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        request_kwargs: dict[str, Any] = {
            "model": self.model,
            "input": self._build_input(prompt=prompt, system=system),
            "max_output_tokens": max_tokens,
        }
        if metadata:
            request_kwargs["metadata"] = self._sanitize_metadata(metadata)
        response = self.client.responses.create(**request_kwargs)
        text = getattr(response, "output_text", "") or ""
        if text:
            return str(text).strip()
        dumped = response.model_dump() if hasattr(response, "model_dump") else {}
        extracted = self._extract_text_from_dump(dumped)
        if extracted.strip():
            return extracted.strip()
        raise RuntimeError(f"OpenAI response did not contain extractable text: {dumped}")

    @staticmethod
    def _sanitize_metadata(metadata: dict[str, Any]) -> dict[str, str]:
        """OpenAI metadata must be dict[str, str]. Serialize non-string values to JSON."""
        sanitized: dict[str, str] = {}
        for key, value in metadata.items():
            if isinstance(value, str):
                sanitized[key] = value
            elif isinstance(value, (list, dict)):
                sanitized[key] = json.dumps(value, separators=(",", ":"))
            else:
                sanitized[key] = str(value)
        return sanitized

    def _build_input(self, *, prompt: str, system: str | None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if system:
            items.append(
                {
                    "role": "system",
                    "content": [{"type": "input_text", "text": system}],
                }
            )
        items.append(
            {
                "role": "user",
                "content": [{"type": "input_text", "text": prompt}],
            }
        )
        return items

    def _extract_text_from_dump(self, payload: dict[str, Any]) -> str:
        output = payload.get("output") or []
        text_parts: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content") or []
            for chunk in content:
                if not isinstance(chunk, dict):
                    continue
                if chunk.get("type") in {"output_text", "text"} and chunk.get("text"):
                    text_parts.append(str(chunk["text"]))
        return "\n".join(text_parts)


__all__ = ["EchoLLMCompletionClient", "OpenAIResponsesLLMClient"]
