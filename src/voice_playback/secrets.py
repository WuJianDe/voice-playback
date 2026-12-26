"""敏感憑證管理（Windows Credential Manager + 環境變數）。

API Key 一律不寫入 config.toml 與日誌檔。
"""

from __future__ import annotations

import logging
import os

import keyring

logger = logging.getLogger(__name__)

SERVICE_NAME = "VoicePlayback"
LLM_API_KEY_NAME = "llm_api_key"
STT_API_KEY_NAME = "stt_api_key"


def get_secret(key_name: str, env_var: str | None = None) -> str:
    """依序從環境變數與系統金鑰圈讀取機密值，查無或金鑰圈不可用時回傳空字串。"""
    if env_var:
        env_val = os.environ.get(env_var, "").strip()
        if env_val:
            return env_val
    try:
        stored = keyring.get_password(SERVICE_NAME, key_name)
        return (stored or "").strip()
    except Exception as exc:
        logger.debug("讀取系統金鑰圈 %s 失敗（已略過）: %s", key_name, exc)
        return ""


def set_secret(key_name: str, value: str) -> bool:
    """將機密值安全儲存至系統金鑰圈；空值則清除。"""
    cleaned = value.strip()
    try:
        if not cleaned:
            delete_secret(key_name)
            return True
        keyring.set_password(SERVICE_NAME, key_name, cleaned)
        return True
    except Exception as exc:
        logger.warning("寫入系統金鑰圈 %s 失敗: %s", key_name, exc)
        return False


def delete_secret(key_name: str) -> bool:
    """從系統金鑰圈移除指定機密值。"""
    try:
        keyring.delete_password(SERVICE_NAME, key_name)
        return True
    except Exception:
        return False


def get_llm_api_key() -> str:
    return get_secret(LLM_API_KEY_NAME, "VP_LLM_API_KEY")


def get_stt_api_key() -> str:
    return get_secret(STT_API_KEY_NAME, "VP_STT_API_KEY")


def mask_secret(value: str) -> str:
    """回傳遮蔽後的字串供 UI 狀態顯示，絕不洩漏完整金鑰。"""
    cleaned = value.strip()
    if not cleaned:
        return "（未設定）"
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:3]}...{cleaned[-4:]}"
