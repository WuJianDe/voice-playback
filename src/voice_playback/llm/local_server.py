"""本機純 GPU 4B 高速潤稿伺服器（llama-server）自動下載與背景無黑窗啟停管理。

獨立運作於專用埠（預設 18181），完全不干擾 D:\\Local-LLM\\Qwen4\\start.bat（8080）。
整顆 4B Q4_K_M 模型（~2.5 GB）直接常駐於 RTX 5060 VRAM，不走 CPU/RAM，達成 ~150–350ms 極速潤稿。
"""

from __future__ import annotations

import atexit
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from voice_playback.config import LLMConfig, get_models_dir
from voice_playback.llm.prompts import build_system_prompt

logger = logging.getLogger(__name__)

FAST_4B_REPO_ID = "unsloth/Qwen3-4B-Instruct-2507-GGUF"
FAST_4B_FILENAME = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
CREATE_NO_WINDOW = 0x08000000


def get_fast_4b_model_path(models_root: Path | None = None) -> Path:
    root = models_root or get_models_dir()
    return root / "llm" / FAST_4B_FILENAME


def is_fast_4b_downloaded(model_path: Path | None = None) -> tuple[bool, float]:
    target = model_path or get_fast_4b_model_path()
    if not target.is_file():
        return False, 0.0
    size_mb = round(target.stat().st_size / (1024 * 1024), 1)
    return size_mb > 1000.0, size_mb


def download_fast_4b_model(models_root: Path | None = None) -> Path:
    """從 HuggingFace 下載純 GPU 高速潤稿模型 Qwen3-4B-Instruct-2507-Q4_K_M.gguf。"""
    target_path = get_fast_4b_model_path(models_root)
    ok, _ = is_fast_4b_downloaded(target_path)
    if ok:
        return target_path

    target_path.parent.mkdir(parents=True, exist_ok=True)
    from huggingface_hub import hf_hub_download

    logger.info("開始下載純 GPU 4B 潤稿模型 %s/%s …", FAST_4B_REPO_ID, FAST_4B_FILENAME)
    downloaded = hf_hub_download(
        repo_id=FAST_4B_REPO_ID,
        filename=FAST_4B_FILENAME,
        local_dir=str(target_path.parent),
    )
    return Path(downloaded)


def build_llama_server_args(
    *,
    server_bin: Path,
    model_path: Path,
    port: int,
) -> list[str]:
    """組裝純 GPU 極速推論參數（全層放 VRAM、開啟 Flash Attention、不啟用 --cpu-moe）。"""
    return [
        str(server_bin),
        "-m",
        str(model_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--ctx-size",
        "4096",
        "--n-gpu-layers",
        "99",
        "--flash-attn",
        "on",
        "--parallel",
        "1",
        "--no-webui",
    ]


class LocalLLMServerManager:
    """隨 Voice Playback 靜默啟停的本機純 GPU llama-server 子進程管理器。"""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        atexit.register(self.stop)

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def update_config(self, config: LLMConfig) -> None:
        with self._lock:
            changed = (
                config.local_server_bin != self._config.local_server_bin
                or config.local_model_path != self._config.local_model_path
                or config.local_server_port != self._config.local_server_port
            )
            self._config = config
            if changed and self.is_running:
                self.stop()

    def _is_endpoint_alive(self, port: int) -> bool:
        try:
            resp = httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.6)
            return resp.status_code == 200
        except Exception:
            return False

    def start_if_configured(
        self,
        *,
        on_status: Callable[[str], None] | None = None,
        wait_ready_sec: float = 25.0,
    ) -> tuple[bool, str]:
        """若符合自動啟動條件且模型存在，於背景無黑窗啟動純 GPU llama-server。"""
        with self._lock:
            cfg = self._config
            if not (cfg.enabled and cfg.provider == "local" and cfg.auto_start_local_server):
                return False, "未啟用自動啟動本機 LLM"

            port = cfg.local_server_port
            # 只在 base_url 指向本管理器管理的專用埠時才自動拉起，絕不干擾使用者手動開的 8080
            if f":{port}" not in cfg.base_url:
                return False, f"目前端點非自動管理埠（{port}）"

            if self._is_endpoint_alive(port):
                return True, f"純 GPU 4B 潤稿伺服器已就緒（:{port}）"

            server_bin = Path(cfg.local_server_bin)
            model_path = Path(cfg.local_model_path)
            if not server_bin.is_file():
                return False, f"找不到 llama-server：{server_bin}"
            if not model_path.is_file():
                return False, f"找不到 4B 模型檔：{model_path}"

            cmd = build_llama_server_args(
                server_bin=server_bin,
                model_path=model_path,
                port=port,
            )
            creationflags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
            if on_status:
                on_status("正在背景載入純 GPU 4B 潤稿模型…")

            logger.info("背景無黑窗啟動純 GPU llama-server（port=%s）", port)
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(server_bin.parent),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )

        deadline = time.monotonic() + wait_ready_sec
        while time.monotonic() < deadline:
            if self._proc is not None and self._proc.poll() is not None:
                return False, f"llama-server 啟動失敗（exit={self._proc.returncode}）"
            if self._is_endpoint_alive(port):
                self._warmup_kv_cache(port, cfg)
                msg = f"純 GPU 4B 潤稿伺服器已就緒（:{port}）"
                if on_status:
                    on_status(msg)
                return True, msg
            time.sleep(0.35)

        return False, "等待純 GPU 4B 潤稿伺服器就緒超時"

    def _warmup_kv_cache(self, port: int, cfg: LLMConfig) -> None:
        """背景預熱 System Prompt KV 快取，讓使用者第一次口述即可直接命中 20ms 快取。"""
        try:
            sys_prompt = build_system_prompt(cfg.strength, custom_prompt=cfg.custom_system_prompt)
            httpx.post(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                json={
                    "model": cfg.model,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": "<transcript>\n測試\n</transcript>"},
                    ],
                    "max_tokens": 1,
                    "temperature": 0.0,
                    "cache_prompt": True,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
                timeout=6.0,
            )
        except Exception:
            pass

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            logger.info("正在關閉背景管理的 llama-server 子進程")
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
