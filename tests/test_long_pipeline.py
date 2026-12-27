"""以模擬辨識、記憶體資料庫和無畫面 Qt 驗證長錄音管線。"""

from pathlib import Path
from unittest.mock import Mock

import httpx
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from voice_playback.config import AppConfig
from voice_playback.core import controller
from voice_playback.platform.win32 import hotkey, injector
from voice_playback.platform.win32.window import ForegroundWindowInfo
from voice_playback.storage.database import Database
from voice_playback.stt import openai_api
from voice_playback.stt.base import STTResult
from voice_playback.ui import settings_window as settings

TARGET = ForegroundWindowInfo(1, "test", "example.exe", 2, False)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication(["pytest", "-platform", "offscreen"])


@pytest.fixture
def pipe(app, monkeypatch):
    cfg = AppConfig()
    cfg.general.play_sound_effects = False
    cfg.audio.vad_enabled = False
    cfg.audio.prewarm_stream = False
    cfg.llm.enabled = False
    cfg.llm.auto_start_local_server = False
    monkeypatch.setattr(controller, "get_foreground_window_info", lambda: TARGET)
    monkeypatch.setattr(controller, "save_config", Mock())
    monkeypatch.setattr(controller, "set_autostart", Mock())
    p = controller.PipelineController(cfg, Database(Path(":memory:")))
    p._injector.inject = Mock(return_value=injector.InjectionResult(success=True))
    p._sensevoice_stt.transcribe = Mock()
    p._refiner.refine = Mock()
    p._refiner.edit_text = Mock()
    yield p
    p.shutdown()


def result(text):
    return STTResult(text, text, "zh", 10, "sensevoice", "test")


def run(pipe, mode="dictate", seconds=60):
    audio = np.broadcast_to(np.float32(1), 16000 * seconds)
    pipe._process_audio(audio, seconds * 1000, seconds * 1000, "mock", TARGET, mode, "原選取")
    assert pipe.current_state == "idle"


@pytest.mark.parametrize("days", [0, 30])
@pytest.mark.parametrize("mode", ["dictate", "edit"])
@pytest.mark.parametrize("middle", [RuntimeError("offline"), result("")])
def test_partial_result_is_recoverable_and_never_injected(pipe, days, mode, middle):
    pipe.config.privacy.history_retention_days = days
    pipe.config.llm.enabled = True
    pipe._sensevoice_stt.transcribe.side_effect = [result("甲"), middle, result("丙")]
    recovered = []
    pipe.recovery_available.connect(lambda reason, text: recovered.append(text))
    run(pipe, mode)
    pipe._injector.inject.assert_not_called()
    pipe._refiner.refine.assert_not_called()
    pipe._refiner.edit_text.assert_not_called()
    assert len(recovered) == 1
    assert recovered[0].startswith("甲 【第 2 段") and recovered[0].endswith(" 丙")
    records = pipe.database.list_transcriptions()
    if days:
        assert records[0].raw_text == recovered[0] and records[0].status == "error"
    else:
        assert not records


def test_transient_retry_progress_and_chunk_lengths_without_vad(pipe):
    events = []
    pipe.state_changed.connect(lambda state, detail: events.append(detail))
    transcribe = pipe._sensevoice_stt.transcribe
    transcribe.side_effect = [httpx.ReadTimeout("test"), result("甲"), result("乙"), result("丙")]
    run(pipe)
    assert [len(c.args[0]) // 16000 for c in transcribe.call_args_list] == [25, 25, 25, 10]
    assert any("2/3" in label for label in events)
    assert pipe._injector.inject.call_args.args[0] == "甲 乙 丙"


@pytest.mark.parametrize(("code", "count"), [(401, 1), (429, 1), (503, 4)])
def test_permanent_or_repeated_errors_stop_requests(pipe, code, count):
    req = httpx.Request("POST", "https://example.invalid")
    transcribe = pipe._sensevoice_stt.transcribe
    transcribe.side_effect = httpx.HTTPStatusError(
        "test", request=req, response=httpx.Response(code)
    )
    run(pipe)
    assert transcribe.call_count == count
    pipe._injector.inject.assert_not_called()


def test_escape_during_stt_cancels_and_allows_next_recording(pipe):
    def cancel(*args, **kwargs):
        assert pipe._hotkey._handle_key_event(hotkey.WM_KEYDOWN, 0x1B)
        pipe._hotkey._handle_key_event(hotkey.WM_KEYUP, 0x1B)
        return result("不要貼上")

    pipe._recorder = Mock()
    pipe._recorder.stop.return_value = (np.ones(16000 * 60), 60000)
    pipe._executor.submit = lambda fn, *args: fn(*args)
    pipe._sensevoice_stt.transcribe.side_effect = cancel
    pipe.start_recording()
    pipe.stop_recording()
    assert pipe.current_state == "idle" and pipe._sensevoice_stt.transcribe.call_count == 1
    pipe._injector.inject.assert_not_called()
    assert not pipe.database.list_transcriptions()
    pipe._sensevoice_stt.transcribe.side_effect = None
    pipe._sensevoice_stt.transcribe.return_value = result("下一次")
    pipe.start_recording()
    pipe.stop_recording()
    pipe._injector.inject.assert_called_once()


def test_cancel_during_edit_prevents_injection(pipe):
    pipe._sensevoice_stt.transcribe.return_value = result("縮短")

    def cancel(*args, **kwargs):
        pipe.cancel_recording()
        return Mock(degraded=False, text="改寫")

    pipe._refiner.edit_text.side_effect = cancel
    run(pipe, "edit", seconds=2)
    pipe._injector.inject.assert_not_called()
    assert not pipe.database.list_transcriptions()


def test_settings_deferred_and_zero_retention_takes_effect_immediately(pipe, monkeypatch):
    pipe._recorder = Mock()
    pipe.config.stt.engine = "openai_compatible"
    pipe.config.stt.api_base_url = "https://first.invalid/v1"
    key = ["first"]
    monkeypatch.setattr(openai_api, "get_stt_api_key", lambda: key[0])
    requests = []

    def handle(req):
        requests.append((req.url.host, req.headers["authorization"], b"whisper-1" in req.content))
        return httpx.Response(200, json={"text": "這是測試內容"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        monkeypatch.setattr(pipe._cloud_stt, "_client", client)
        pipe.start_recording()
        new = pipe.config.model_copy(deep=True)
        new.stt.api_base_url = "https://second.invalid/v1"
        new.stt.api_model = "next"
        new.privacy.history_retention_days = 0
        key[0] = "second"
        pipe.apply_config(new)
        assert pipe.config is not new and pipe.preferences is new
        run(pipe)
        assert requests == [("first.invalid", "Bearer first", True)] * 3
        assert pipe.config is new and not pipe.database.list_transcriptions()
        assert pipe._session_cloud is None


def test_settings_limit_cancel_and_manual_recovery(pipe, monkeypatch):
    for name in ("get_llm_api_key", "get_stt_api_key"):
        monkeypatch.setattr(settings, name, lambda: "")
    monkeypatch.setattr(settings, "list_model_statuses", lambda: [])
    monkeypatch.setattr(settings, "list_input_devices", lambda **kw: [])
    monkeypatch.setattr(settings, "is_autostart_enabled", lambda: False)
    window = settings.SettingsWindow(pipe)
    spin = window._record_limit_spin
    assert (spin.minimum(), spin.value(), spin.maximum()) == (5, 600, 1800)
    spin.setValue(1800)
    window._save_all_settings(show_notice=False)
    assert pipe._recorder.max_seconds == 1800
    pipe._set_state("refining", "潤稿中（2/4）")
    assert "2/4" in window._quick_status_lbl.text()
    window._quick_pause_btn.click()
    assert pipe._cancel.is_set()
    pipe.recovery_available.emit("未貼上", "保留的結果")
    assert not window._recovery_box.isHidden()
    assert window._recovery_text.toPlainText() == "保留的結果"
    window._discard_recovery()
    assert window._recovery_box.isHidden() and not window._recovery_text.toPlainText()
    window.deleteLater()


def test_worker_finishes_before_pending_settings_apply(pipe, app):
    import threading

    started = threading.Event()
    resume = threading.Event()

    def transcribe(*args, **kwargs):
        started.set()
        assert resume.wait(5)
        return result("完成")

    pipe._sensevoice_stt.transcribe.side_effect = transcribe
    pipe._recorder = Mock()
    pipe._recorder.stop.return_value = (np.ones(16000), 1000)
    pipe.start_recording()
    pipe.stop_recording()
    assert started.wait(5)
    try:
        new = pipe.config.model_copy(deep=True)
        new.audio.preview_interval_ms = 2800
        pipe.apply_config(new)
        assert pipe._preview_timer.interval() == 1600
    finally:
        resume.set()
    pipe._executor.submit(lambda: None).result(timeout=5)
    app.processEvents()
    assert pipe.current_state == "idle" and pipe.config is new
    assert pipe._preview_timer.interval() == 2800
    pipe._injector.inject.assert_called_once()


def test_optional_preview_failure_does_not_fail_warmup(pipe, monkeypatch):
    pipe.config.stt.engine = "faster_whisper"
    monkeypatch.setattr(controller, "is_sensevoice_downloaded", lambda: (True, None))
    pipe._executor.submit = lambda fn: fn()
    pipe._whisper_stt.warmup = Mock()
    pipe._sensevoice_stt.warmup = Mock(side_effect=RuntimeError("preview"))
    messages = []
    pipe.toast_message.connect(lambda kind, message: messages.append(kind))
    pipe.warmup_stt_async()
    pipe._whisper_stt.warmup.assert_called_once()
    pipe._sensevoice_stt.warmup.assert_called_once()
    assert "error" not in messages


def test_focus_loss_recovers_final_result_without_history(pipe):
    pipe.config.privacy.history_retention_days = 0
    pipe._sensevoice_stt.transcribe.return_value = result("完成")
    pipe._injector.inject.return_value = injector.InjectionResult(False, message="焦點變更")
    recovered = []
    pipe.recovery_available.connect(lambda reason, text: recovered.append(text))
    run(pipe, seconds=3)
    assert recovered == ["完成"]
    assert not pipe.database.list_transcriptions()
