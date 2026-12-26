"""OpenAI-Compatible LLM 潤稿客戶端（預設對接本機 Qwen4 llama-server，亦支援雲端 API）。"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

import httpx

from voice_playback.config import LLMConfig, LLMStrength
from voice_playback.llm.base import LLMResult
from voice_playback.llm.prompts import (
    build_edit_system_prompt,
    build_edit_user_prompt,
    build_system_prompt,
    build_user_prompt,
)
from voice_playback.secrets import get_llm_api_key

logger = logging.getLogger(__name__)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_UNCLOSED_THINK_RE = re.compile(r"<think>.*", re.DOTALL | re.IGNORECASE)
_TRANSCRIPT_TAG_RE = re.compile(
    r"^\s*<transcript>\s*(.*?)\s*</transcript>\s*$", re.DOTALL | re.IGNORECASE
)


_SELECTED_TAG_RE = re.compile(
    r"^\s*<selected_text>\s*(.*?)\s*</selected_text>\s*$",
    re.DOTALL | re.IGNORECASE,
)


def sanitize_llm_output(text: str) -> str:
    """移除模型偶發輸出的思考標籤、外層 XML 標籤或首尾多餘空白。"""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    cleaned = _UNCLOSED_THINK_RE.sub("", cleaned).strip()
    for tag_re in (_TRANSCRIPT_TAG_RE, _SELECTED_TAG_RE):
        match = tag_re.match(cleaned)
        if match:
            cleaned = match.group(1).strip()
    return cleaned


def is_output_anomalous(raw_text: str, refined_text: str, max_length_ratio: float) -> bool:
    """檢查潤稿輸出是否異常暴增（疑似把口述當問題自行回答）。"""
    if not refined_text:
        return True
    raw_len = len(raw_text.strip())
    ref_len = len(refined_text.strip())
    if raw_len == 0:
        return True
    # 短句（例如 8 字以內）給予固定寬容額度避免補標點被誤判
    allowed_max = max(int(raw_len * max_length_ratio), raw_len + 40)
    return ref_len > allowed_max


class OpenAICompatibleRefiner:
    """支援本機 llama-server (Qwen4) / Ollama / 雲端 OpenAI-Compatible API 的潤稿器。"""

    def __init__(self, config: LLMConfig, client: httpx.Client | None = None) -> None:
        self._config = config
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=config.timeout_seconds)

    def update_config(self, config: LLMConfig) -> None:
        self._config = config
        if self._owns_client:
            self._client.timeout = httpx.Timeout(config.timeout_seconds)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._config.provider == "cloud":
            api_key = get_llm_api_key()
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
        else:
            # 本機伺服器（如 llama-server / Ollama）預設免憑證，避免每次存取系統金鑰圈增加延遲
            env_key = os.environ.get("VP_LLM_API_KEY", "").strip()
            headers["Authorization"] = f"Bearer {env_key or 'local-no-key'}"
        return headers

    def check_health(self) -> tuple[bool, str]:
        """檢查目前設定的 LLM 端點是否可連線。"""
        url = f"{self._config.base_url.rstrip('/')}/models"
        try:
            resp = self._client.get(url, headers=self._headers(), timeout=3.0)
            if resp.status_code == 200:
                data = resp.json()
                models = [m.get("id", "") for m in data.get("data", []) if isinstance(m, dict)]
                if models:
                    return True, f"連線正常（偵測到模型：{', '.join(models[:3])}）"
                return True, "連線正常"
            return False, f"伺服器回應 HTTP {resp.status_code}"
        except httpx.ConnectError:
            return False, f"無法連線至 {self._config.base_url}（請確認 llama-server 是否已啟動）"
        except httpx.TimeoutException:
            return False, f"連線至 {self._config.base_url} 超時"
        except Exception as exc:
            return False, f"檢查失敗：{exc}"

    def refine(
        self,
        transcript: str,
        *,
        glossary: str = "",
        target_app: str = "",
        strength_override: LLMStrength | None = None,
        custom_prompt_override: str = "",
    ) -> LLMResult:
        raw = transcript.strip()
        if not raw or not self._config.enabled:
            return LLMResult(text=raw, latency_ms=0, model="", degraded=False)

        merged_custom = "\n".join(
            part
            for part in (
                self._config.custom_system_prompt.strip(),
                custom_prompt_override.strip(),
            )
            if part
        )
        system_prompt = build_system_prompt(
            strength_override or self._config.strength,
            glossary=glossary,
            custom_prompt=merged_custom,
            target_app=target_app,
        )
        user_prompt = build_user_prompt(raw)

        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self._config.temperature,
            "max_tokens": max(128, min(2048, len(raw) * 3 + 96)),
            "stream": False,
        }
        # 針對本機 llama.cpp (Qwen3/Qwen4) 強制關閉思考模式並重用 KV 快取壓低延遲
        if self._config.provider == "local":
            payload["cache_prompt"] = True
            if self._config.disable_thinking:
                payload["chat_template_kwargs"] = {"enable_thinking": False}

        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        req_timeout = httpx.Timeout(
            self._config.timeout_seconds,
            connect=0.6 if self._config.provider == "local" else 4.0,
        )
        t0 = time.perf_counter()
        try:
            resp = self._client.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=req_timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            latency_ms = int((time.perf_counter() - t0) * 1000)

            choices = data.get("choices") or []
            content = ""
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or "")

            cleaned = sanitize_llm_output(content)
            if is_output_anomalous(raw, cleaned, self._config.max_length_ratio):
                logger.warning("LLM 潤稿長度異常或為空，自動降級回原始辨識文字")
                return LLMResult(
                    text=raw,
                    latency_ms=latency_ms,
                    model=self._config.model,
                    degraded=True,
                    reason="潤稿輸出異常，已改用原始辨識",
                )

            return LLMResult(
                text=cleaned,
                latency_ms=latency_ms,
                model=str(data.get("model") or self._config.model),
                degraded=False,
            )
        except httpx.TimeoutException:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("LLM 潤稿超時（%.1fs），自動降級回原文", self._config.timeout_seconds)
            return LLMResult(
                text=raw,
                latency_ms=latency_ms,
                model=self._config.model,
                degraded=True,
                reason="潤稿超時，已貼上原始辨識",
            )
        except httpx.ConnectError:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("無法連線至 LLM 端點 %s，自動降級回原文", self._config.base_url)
            return LLMResult(
                text=raw,
                latency_ms=latency_ms,
                model=self._config.model,
                degraded=True,
                reason="無法連線潤稿伺服器，已貼上原始辨識",
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("LLM 潤稿失敗，自動降級回原文: %s", exc)
            return LLMResult(
                text=raw,
                latency_ms=latency_ms,
                model=self._config.model,
                degraded=True,
                reason="潤稿失敗，已貼上原始辨識",
            )

    def edit_text(
        self,
        selected_text: str,
        instruction: str,
        *,
        glossary: str = "",
        target_app: str = "",
    ) -> LLMResult:
        """Speak-to-Edit：依口述指令改寫選取文字，失敗時安全回傳原文不破壞內容。"""
        selected = selected_text.strip()
        cmd = instruction.strip()
        if not selected or not cmd:
            return LLMResult(
                text=selected,
                latency_ms=0,
                model="",
                degraded=True,
                reason="缺少選取文字或改寫指令",
            )

        system_prompt = build_edit_system_prompt(glossary=glossary, target_app=target_app)
        user_prompt = build_edit_user_prompt(selected, cmd)

        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": min(0.3, self._config.temperature + 0.1),
            "max_tokens": max(256, min(4096, len(selected) * 4 + 256)),
            "stream": False,
        }
        if self._config.provider == "local":
            payload["cache_prompt"] = True
            if self._config.disable_thinking:
                payload["chat_template_kwargs"] = {"enable_thinking": False}

        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        t0 = time.perf_counter()
        try:
            resp = self._client.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=max(self._config.timeout_seconds, 12.0),
            )
            resp.raise_for_status()
            data = resp.json()
            latency_ms = int((time.perf_counter() - t0) * 1000)

            choices = data.get("choices") or []
            content = ""
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or "")

            cleaned = sanitize_llm_output(content)
            if not cleaned:
                return LLMResult(
                    text=selected,
                    latency_ms=latency_ms,
                    model=self._config.model,
                    degraded=True,
                    reason="AI 改寫輸出為空，未覆蓋原文",
                )
            return LLMResult(
                text=cleaned,
                latency_ms=latency_ms,
                model=str(data.get("model") or self._config.model),
                degraded=False,
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Speak-to-Edit 呼叫失敗: %s", exc)
            return LLMResult(
                text=selected,
                latency_ms=latency_ms,
                model=self._config.model,
                degraded=True,
                reason="AI 改寫伺服器連線失敗，未覆蓋原文",
            )
