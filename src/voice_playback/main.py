"""Voice Playback 主進入點與 CLI 診斷／下載／測速工具。"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from voice_playback.config import get_app_data_dir, get_config_path, get_database_path, load_config
from voice_playback.platform.win32.cuda_dll import register_cuda_dll_directories
from voice_playback.platform.win32.single_instance import SingleInstanceGuard


def _setup_logging(level: str) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        log_path = get_app_data_dir() / "app.log"
        handlers.append(
            RotatingFileHandler(
                log_path,
                maxBytes=2 * 1024 * 1024,
                backupCount=2,
                encoding="utf-8",
            )
        )
    except OSError:
        pass
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def _cmd_check_gpu() -> int:
    dirs = register_cuda_dll_directories()
    print(f"已註冊 CUDA DLL 目錄（{len(dirs)} 個）：")
    for d in dirs:
        print(f"  - {d}")

    import ctranslate2

    count = ctranslate2.get_cuda_device_count()
    print(f"CTranslate2 版本：{ctranslate2.__version__}")
    print(f"偵測到 CUDA GPU 數量：{count}")
    if count > 0:
        types = sorted(ctranslate2.get_supported_compute_types("cuda"))
        print(f"支援的 CUDA 精度：{', '.join(types)}")
        return 0
    print("⚠️ 未偵測到可用 CUDA 裝置，將僅能使用 CPU 模式。")
    return 1


def _cmd_check_llm(base_url_override: str | None = None) -> int:
    from voice_playback.llm.openai_compat import OpenAICompatibleRefiner

    cfg = load_config()
    llm_cfg = cfg.llm.model_copy(deep=True)
    if base_url_override:
        llm_cfg.base_url = base_url_override
    llm_cfg.enabled = True

    refiner = OpenAICompatibleRefiner(llm_cfg)
    try:
        ok, msg = refiner.check_health()
        print(f"LLM 端點：{llm_cfg.base_url}（model={llm_cfg.model}）")
        print(f"健康檢查：{'OK' if ok else 'FAIL'} - {msg}")
        if not ok:
            return 1

        sample = "呃我想要問一下我本季有什麼可以跑的因為我想要轉移喔不對轉譯速度比較快一點"
        print(f"測試輸入：{sample}")
        res = refiner.refine(sample)
        print(f"潤稿輸出：{res.text}")
        print(f"耗時：{res.latency_ms} ms（degraded={res.degraded}）")
        return 0 if not res.degraded else 2
    finally:
        refiner.close()


def _cmd_download(model_id: str) -> int:
    from voice_playback.stt.model_manager import download_stt_model

    print(f"開始下載語音模型：{model_id}…")
    path = download_stt_model(model_id)
    print(f"下載完成：{path}")
    return 0


def _cmd_setup_fast() -> int:
    """一鍵下載 SenseVoiceSmall INT8 + 純 GPU Qwen3-4B-Instruct-2507 並套用極速預設。"""
    from voice_playback.config import save_config
    from voice_playback.llm.local_server import download_fast_4b_model
    from voice_playback.stt.sensevoice import download_sensevoice_model

    print("[1/3] 檢查／下載 SenseVoiceSmall INT8 ONNX 模型（~230 MB）…")
    sv_dir = download_sensevoice_model()
    print(f"      已就緒：{sv_dir}")

    print("[2/3] 檢查／下載純 GPU Qwen3-4B-Instruct-2507 Q4_K_M 模型（~2.5 GB）…")
    gguf_path = download_fast_4b_model()
    print(f"      已就緒：{gguf_path}")

    print("[3/3] 更新設定檔為極速方案 B（SenseVoiceSmall + 純 GPU 4B :18181）…")
    cfg = load_config()
    cfg.audio.prewarm_stream = True
    cfg.stt.engine = "sensevoice"
    cfg.llm.enabled = True
    cfg.llm.provider = "local"
    cfg.llm.base_url = f"http://127.0.0.1:{cfg.llm.local_server_port}/v1"
    cfg.llm.model = "qwen3-4b-fast"
    cfg.llm.disable_thinking = True
    cfg.llm.timeout_seconds = 8.0
    cfg.llm.auto_start_local_server = True
    cfg.llm.local_model_path = str(gguf_path)
    saved = save_config(cfg)
    print(f"      已儲存設定：{saved}")
    return 0


def _cmd_benchmark_ab(rounds: int = 3) -> int:
    """執行交錯 A/B 實測：比較 SenseVoiceSmall vs faster-whisper turbo 及純 GPU 4B 潤稿速度。"""
    import time

    import numpy as np

    from voice_playback.config import LLMConfig, STTConfig
    from voice_playback.llm.local_server import LocalLLMServerManager
    from voice_playback.llm.openai_compat import OpenAICompatibleRefiner
    from voice_playback.stt.faster_whisper import FasterWhisperEngine
    from voice_playback.stt.sensevoice import SenseVoiceEngine

    audio = (
        np.sin(2 * np.pi * 440 * np.linspace(0, 5, 16000 * 5, dtype=np.float32)) * 0.03
    ).astype(np.float32)

    sv = SenseVoiceEngine(STTConfig(engine="sensevoice"))
    fw = FasterWhisperEngine(
        STTConfig(engine="faster_whisper", model_id="turbo", compute_type="float16", beam_size=1)
    )
    t0 = time.perf_counter()
    sv.warmup()
    sv_load = time.perf_counter() - t0
    t0 = time.perf_counter()
    fw.warmup()
    fw_load = time.perf_counter() - t0

    # 預熱各 1 次避免冷啟動偏差
    sv.transcribe(audio, 16000)
    fw.transcribe(audio, 16000)

    sv_times: list[int] = []
    fw_times: list[int] = []
    for i in range(rounds):
        # 交錯順序（AB / BA）消除熱節流與快取偏移
        if i % 2 == 0:
            sv_times.append(sv.transcribe(audio, 16000).latency_ms)
            fw_times.append(fw.transcribe(audio, 16000).latency_ms)
        else:
            fw_times.append(fw.transcribe(audio, 16000).latency_ms)
            sv_times.append(sv.transcribe(audio, 16000).latency_ms)

    sv.unload()
    fw.unload()

    print("=== STT 交錯 A/B 實測（5 秒音訊） ===")
    print(
        f"SenseVoiceSmall (ONNX CPU, 0 VRAM): 載入 {sv_load:.2f}s | "
        f"各次 {sv_times} ms | 平均 {sum(sv_times) / len(sv_times):.0f} ms"
    )
    print(
        f"faster-whisper turbo (RTX 5060 fp16): 載入 {fw_load:.2f}s | "
        f"各次 {fw_times} ms | 平均 {sum(fw_times) / len(fw_times):.0f} ms"
    )

    cfg = load_config()
    test_port = 18199
    llm_cfg = LLMConfig(
        enabled=True,
        provider="local",
        base_url=f"http://127.0.0.1:{test_port}/v1",
        model="qwen3-4b-fast",
        disable_thinking=True,
        timeout_seconds=15.0,
        auto_start_local_server=True,
        local_server_bin=cfg.llm.local_server_bin,
        local_model_path=cfg.llm.local_model_path,
        local_server_port=test_port,
    )
    mgr = LocalLLMServerManager(llm_cfg)
    refiner = OpenAICompatibleRefiner(llm_cfg)
    try:
        t_start = time.perf_counter()
        ok, msg = mgr.start_if_configured(wait_ready_sec=30.0)
        load_4b = time.perf_counter() - t_start
        print(f"\n=== 純 GPU 4B 潤稿實測（{msg}，啟動 {load_4b:.2f}s） ===")
        if not ok:
            return 1
        samples = [
            "呃我想要問一下我本季有什麼可以跑的因為我想要轉移喔不對轉譯速度比較快一點",
            "我們約禮拜二下午三點喔不對改禮拜三下午四點在公司見",
            "幫我檢查一下這個 API 的回傳格式有沒有少欄位然後順便跑一次測試",
        ]
        latencies: list[int] = []
        for idx, text in enumerate(samples, 1):
            res = refiner.refine(text)
            latencies.append(res.latency_ms)
            print(f"  [{idx}] {res.latency_ms} ms (degraded={res.degraded}) -> {res.text}")
        edit_res = refiner.edit_text("請問明天下午三點方便開會嗎？", "幫我翻成自然簡短的英文")
        print(f"  [Speak-to-Edit] {edit_res.latency_ms} ms -> {edit_res.text}")
        warm_avg = sum(latencies[1:]) / max(1, len(latencies[1:]))
        print(f"純 GPU 4B 熱機平均潤稿延遲：{warm_avg:.0f} ms")
        return 0
    finally:
        refiner.close()
        mgr.stop()


def _cmd_benchmark(model_id: str, compute_type: str, local_only: bool) -> int:
    from voice_playback.stt.model_manager import benchmark_stt_model

    print(f"開始測速：model={model_id}, device=cuda, compute_type={compute_type}, beam_size=1")
    res = benchmark_stt_model(
        model_id,
        device="cuda",
        compute_type=compute_type,
        local_only=local_only,
    )
    print(f"解析倉庫：{res.resolved_id}")
    print(f"模型載入耗時：{res.load_sec:.2f} s")
    print(f"第 1 次推論（5s 音訊）：{res.cold_ms} ms")
    print(f"第 2 次推論（5s 音訊）：{res.warm_ms} ms")
    return 0


def _notify_running_instance(pipe_name: str = "VoicePlaybackIPC") -> bool:
    """若已有實例在執行，透過 QLocalSocket 喚醒其主視窗。"""
    try:
        from PySide6.QtNetwork import QLocalSocket

        sock = QLocalSocket()
        sock.connectToServer(pipe_name)
        if sock.waitForConnected(400):
            sock.write(b"SHOW")
            sock.flush()
            sock.waitForBytesWritten(400)
            sock.disconnectFromServer()
            return True
    except Exception:
        pass
    return False


def _run_gui(*, warmup: bool, open_settings_on_start: bool) -> int:
    register_cuda_dll_directories()
    cfg = load_config()
    _setup_logging(cfg.general.log_level)

    guard = SingleInstanceGuard()
    if not guard.acquire():
        _notify_running_instance()
        return 0

    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    from voice_playback.core.controller import PipelineController
    from voice_playback.storage.database import Database
    from voice_playback.ui.overlay import FloatingOverlay
    from voice_playback.ui.settings_window import SettingsWindow
    from voice_playback.ui.tray import TrayController

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Voice Playback")

    from pathlib import Path

    from PySide6.QtGui import QIcon

    icon_path = Path(__file__).resolve().parents[2] / "assets" / "voice_playback.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    db = Database(get_database_path())
    controller = PipelineController(cfg, db)
    overlay = FloatingOverlay()
    settings_win = SettingsWindow(controller)

    def _show_settings() -> None:
        settings_win.showNormal()
        settings_win.show()
        settings_win.raise_()
        settings_win.activateWindow()

    ipc_server = QLocalServer()
    QLocalServer.removeServer("VoicePlaybackIPC")
    if ipc_server.listen("VoicePlaybackIPC"):

        def _on_ipc_connection() -> None:
            while ipc_server.hasPendingConnections():
                conn = ipc_server.nextPendingConnection()
                if conn is not None:
                    conn.waitForReadyRead(200)
                    conn.close()
                    conn.deleteLater()
            _show_settings()

        ipc_server.newConnection.connect(_on_ipc_connection)

    def _quit_app() -> None:
        ipc_server.close()
        tray.hide()
        overlay.hide_overlay()
        controller.shutdown()
        guard.release()
        app.quit()

    tray = TrayController(
        llm_enabled=cfg.llm.enabled,
        on_open_settings=_show_settings,
        on_toggle_llm=controller.toggle_llm_enabled,
        on_toggle_pause=lambda: tray.sync_paused_checked(controller.toggle_pause()),
        on_unload_vram=controller.unload_stt_model,
        on_quit=_quit_app,
    )

    controller.state_changed.connect(overlay.show_state)
    controller.state_changed.connect(tray.set_state)
    controller.level_changed.connect(overlay.push_level)
    controller.preview_text_changed.connect(overlay.set_preview_text)
    controller.toast_message.connect(overlay.show_toast)
    controller.config_changed.connect(lambda c: tray.sync_llm_checked(c.llm.enabled))

    tray.show()
    controller.start(warmup=warmup)

    if open_settings_on_start:
        _show_settings()
    else:
        hint = (
            f"按一下 {cfg.hotkey.dictation_key} 開始／結束錄音"
            if cfg.hotkey.trigger_mode == "toggle"
            else f"按住 {cfg.hotkey.dictation_key} 說話"
        )
        overlay.show_toast("info", f"Voice Playback 已就緒（{hint}）")

    try:
        return int(app.exec())
    finally:
        guard.release()


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="voice-playback",
        description="Windows 11 即時語音轉文字與 AI 潤稿桌面工具",
    )
    parser.add_argument(
        "--check-gpu",
        action="store_true",
        help="檢查 RTX 5060 CUDA 與 CTranslate2 環境",
    )
    parser.add_argument(
        "--check-llm",
        action="store_true",
        help="測試本機 Qwen4 或設定的 LLM 潤稿連線",
    )
    parser.add_argument("--llm-url", metavar="URL", help="搭配 --check-llm 暫時覆寫 LLM Base URL")
    parser.add_argument(
        "--download",
        metavar="MODEL",
        help="預先下載指定 CTranslate2 語音模型（如 turbo / breeze-asr-25）",
    )
    parser.add_argument(
        "--setup-fast",
        action="store_true",
        help="一鍵下載 SenseVoiceSmall + 純 GPU 4B 模型並套用極速預設",
    )
    parser.add_argument(
        "--benchmark-ab",
        action="store_true",
        help="執行交錯 A/B 實測比較 SenseVoice、turbo 與純 GPU 4B 潤稿延遲",
    )
    parser.add_argument(
        "--benchmark",
        metavar="MODEL",
        help="在 GPU 上實測指定語音模型推論延遲（如 medium / turbo / breeze-asr-25）",
    )
    parser.add_argument("--compute-type", default="float16", help="測速精度（預設 float16）")
    parser.add_argument("--local-only", action="store_true", help="測速時僅使用本機快取模型")
    parser.add_argument("--no-warmup", action="store_true", help="啟動時不預先載入語音模型")
    parser.add_argument("--show-settings", action="store_true", help="啟動後直接顯示設定視窗")
    parser.add_argument("--config-path", action="store_true", help="顯示目前設定檔路徑並結束")

    args = parser.parse_args(argv)
    if args.config_path:
        print(get_config_path())
        return 0
    if args.check_gpu:
        return _cmd_check_gpu()
    if args.check_llm:
        return _cmd_check_llm(args.llm_url)
    if args.download:
        return _cmd_download(args.download)
    if args.setup_fast:
        return _cmd_setup_fast()
    if args.benchmark_ab:
        return _cmd_benchmark_ab()
    if args.benchmark:
        return _cmd_benchmark(args.benchmark, args.compute_type, args.local_only)

    return _run_gui(warmup=not args.no_warmup, open_settings_on_start=args.show_settings)


if __name__ == "__main__":
    raise SystemExit(cli())
