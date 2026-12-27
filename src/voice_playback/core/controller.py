"""主狀態機與語音轉錄管線協調器（整合 SenseVoice 極速引擎、零等待預熱與純 GPU 4B 自動啟停）。"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import CancelledError, ThreadPoolExecutor

import httpx
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from voice_playback.audio.recorder import AudioRecorder
from voice_playback.audio.sounds import SoundFeedback
from voice_playback.audio.vad import VoiceActivityDetector, group_speech_chunks
from voice_playback.config import AppConfig, save_config
from voice_playback.core.dictionary import (
    apply_replacements,
    build_llm_glossary,
    build_stt_initial_prompt,
)
from voice_playback.core.profiles import match_app_profile
from voice_playback.llm.local_server import LocalLLMServerManager
from voice_playback.llm.openai_compat import OpenAICompatibleRefiner
from voice_playback.platform.win32.autostart import set_autostart
from voice_playback.platform.win32.hotkey import GlobalHotkeyListener
from voice_playback.platform.win32.injector import TextInjector
from voice_playback.platform.win32.window import ForegroundWindowInfo, get_foreground_window_info
from voice_playback.secrets import LLM_API_KEY_NAME, STT_API_KEY_NAME, set_secret
from voice_playback.storage.database import Database
from voice_playback.stt.base import STTEngine, STTResult
from voice_playback.stt.faster_whisper import FasterWhisperEngine
from voice_playback.stt.model_manager import benchmark_stt_model, download_stt_model
from voice_playback.stt.openai_api import OpenAICompatibleSTTEngine
from voice_playback.stt.sensevoice import SenseVoiceEngine, is_sensevoice_downloaded

logger = logging.getLogger(__name__)


class PipelineController(QObject):
    """整合雙快捷鍵、預熱錄音、即時預覽、SenseVoice/Whisper、純 GPU 4B 潤稿與背景還原注入。"""

    # state: "idle" | "recording" | "loading" | "transcribing" | "refining" | "injecting" | "paused"
    state_changed = Signal(str, str)
    level_changed = Signal(float)
    preview_text_changed = Signal(str)
    # kind: "done" | "info" | "warning" | "error"
    toast_message = Signal(str, str)
    history_updated = Signal()
    recovery_available = Signal(str, str)
    model_status_changed = Signal(str)
    llm_status_changed = Signal(str)
    model_task_finished = Signal(bool, str)
    config_changed = Signal(object)

    def __init__(self, config: AppConfig, database: Database) -> None:
        super().__init__()
        self.config = config
        self.database = database
        self.database.seed_default_app_profiles()

        self._state_lock = threading.RLock()
        self._state = "idle"
        self._pending_config: AppConfig | None = None
        self._cancel = threading.Event()
        self._closing = False
        self._session_cloud: OpenAICompatibleSTTEngine | None = None
        self._session_refiner: OpenAICompatibleRefiner | None = None
        self._session_mode = "dictate"  # "dictate" | "edit"
        self._selected_text_for_edit = ""
        self._target_window = ForegroundWindowInfo(0, "", "", 0, False)
        self._preview_busy = False
        self._recording_epoch = 0

        self._sounds = SoundFeedback(
            enabled=config.general.play_sound_effects,
            volume=config.general.sound_volume,
        )
        self._recorder = AudioRecorder(
            sample_rate=config.audio.sample_rate,
            device_id=config.audio.device_id,
            max_seconds=config.audio.max_record_seconds,
            prewarm_stream=config.audio.prewarm_stream,
            pre_roll_ms=config.audio.pre_roll_ms,
            on_level=self._on_audio_level,
            on_max_duration=self.stop_recording,
        )
        self._vad = VoiceActivityDetector(
            threshold=config.audio.vad_threshold,
            min_speech_ms=config.audio.min_speech_ms,
        )
        self._sensevoice_stt = SenseVoiceEngine(config.stt)
        self._whisper_stt = FasterWhisperEngine(config.stt)
        self._cloud_stt = OpenAICompatibleSTTEngine(config.stt)
        self._refiner = OpenAICompatibleRefiner(config.llm)
        self._local_llm_server = LocalLLMServerManager(config.llm)
        self._injector = TextInjector(config.injection)
        self._hotkey = GlobalHotkeyListener(
            dictation_key=config.hotkey.dictation_key,
            edit_command_key=config.hotkey.edit_command_key,
            cancel_key=config.hotkey.cancel_key,
            trigger_mode=config.hotkey.trigger_mode,
            hybrid_hold_ms=config.hotkey.hybrid_hold_ms,
            on_start=self.start_recording,
            on_stop=self.stop_recording,
            on_cancel=self.cancel_recording,
            on_edit_start=self.start_edit_recording,
        )

        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vp-worker")
        self._preview_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vp-preview")
        self._bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vp-bg")

        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(60_000)
        self._idle_timer.timeout.connect(self._check_idle_unload)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(config.audio.preview_interval_ms)
        self._preview_timer.timeout.connect(self._tick_streaming_preview)
        # 透過 Qt Signal 確保 _preview_timer 一律在 Qt 主執行緒啟停
        self.state_changed.connect(self._sync_preview_timer)
        self.state_changed.connect(self._apply_pending_config)

    @property
    def preferences(self) -> AppConfig:
        return self._pending_config or self.config

    def _apply_pending_config(self, state: str, _detail: str) -> None:
        if state not in ("idle", "paused"):
            return
        with self._state_lock:
            if self._pending_config is not None and not self._closing:
                cfg = self._pending_config
                self._pending_config = None
                self._activate_config(cfg)

    def _sync_preview_timer(self, state: str, _detail: str) -> None:
        if state == "recording" and self.config.audio.streaming_preview:
            self._preview_timer.start()
        else:
            self._preview_timer.stop()

    @property
    def current_state(self) -> str:
        with self._state_lock:
            return self._state

    @property
    def is_paused(self) -> bool:
        return self._hotkey.is_paused

    def _active_stt_engine(
        self,
    ) -> SenseVoiceEngine | FasterWhisperEngine | OpenAICompatibleSTTEngine:
        if self.config.stt.engine == "sensevoice":
            return self._sensevoice_stt
        if self.config.stt.engine == "openai_compatible":
            return self._cloud_stt
        return self._whisper_stt

    @property
    def is_stt_loaded(self) -> bool:
        return self._active_stt_engine().is_loaded

    def _set_state(self, state: str, detail: str = "") -> None:
        with self._state_lock:
            self._state = state
        self.state_changed.emit(state, detail)

    def start(self, *, warmup: bool = False) -> None:
        self.database.prune_old_transcriptions(self.config.privacy.history_retention_days)
        if self.config.audio.prewarm_stream:
            self._recorder.prewarm()
        self._hotkey.start()
        self._idle_timer.start()
        self._emit_model_status()
        if warmup and self.config.stt.engine in ("sensevoice", "faster_whisper"):
            self.warmup_stt_async()
        if (
            self.config.llm.enabled
            and self.config.llm.provider == "local"
            and self.config.llm.auto_start_local_server
        ):
            self.start_local_llm_async()

    def shutdown(self) -> None:
        with self._state_lock:
            self._closing = True
            self._cancel.set()
        self._idle_timer.stop()
        self._preview_timer.stop()
        self._hotkey.stop()
        self._recorder.close()
        self._preview_executor.shutdown(wait=False, cancel_futures=True)
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._bg_executor.shutdown(wait=False, cancel_futures=True)
        self._sensevoice_stt.unload()
        self._whisper_stt.unload()
        self._local_llm_server.stop()
        self._cloud_stt.close()
        self._refiner.close()
        self.database.close()

    def _on_audio_level(self, level: float) -> None:
        self.level_changed.emit(level)

    def _emit_model_status(self) -> None:
        eng = self.config.stt.engine
        if eng == "openai_compatible":
            self.model_status_changed.emit(f"雲端 STT（{self.config.stt.api_model}）")
        elif eng == "sensevoice":
            state = "已載入（零顯存）" if self._sensevoice_stt.is_loaded else "待機未載入"
            self.model_status_changed.emit(f"SenseVoiceSmall ONNX：{state}")
        elif self._whisper_stt.is_loaded:
            self.model_status_changed.emit(
                f"已載入：{self.config.stt.model_id}（{self._whisper_stt.active_device}）"
            )
        else:
            self.model_status_changed.emit(
                f"待機未載入：{self.config.stt.model_id}（首次錄音時載入）"
            )

    def _check_idle_unload(self) -> None:
        if self.current_state != "idle":
            return
        unloaded_w = self._whisper_stt.unload_if_idle(self.config.stt.idle_unload_minutes)
        unloaded_s = self._sensevoice_stt.unload_if_idle(self.config.stt.idle_unload_minutes)
        if unloaded_w or unloaded_s:
            self._emit_model_status()

    def apply_config(
        self,
        new_config: AppConfig,
        *,
        persist: bool = True,
        sync_autostart: bool = True,
        stt_key: str = "",
        llm_key: str = "",
    ) -> None:
        with self._state_lock:
            if stt_key and not set_secret(STT_API_KEY_NAME, stt_key):
                raise RuntimeError("無法儲存語音辨識金鑰")
            if llm_key and not set_secret(LLM_API_KEY_NAME, llm_key):
                raise RuntimeError("無法儲存潤稿金鑰")
            if persist:
                save_config(new_config)
            if self._state in ("idle", "paused"):
                self._pending_config = None
                self._activate_config(new_config)
            else:
                self._pending_config = new_config
        self.config_changed.emit(new_config)
        if sync_autostart:
            try:
                set_autostart(new_config.general.start_on_boot)
            except Exception as exc:
                logger.warning("同步開機自動啟動設定失敗: %s", exc)

    def _activate_config(self, new_config: AppConfig) -> None:
        self.config = new_config
        self._sounds.configure(
            enabled=new_config.general.play_sound_effects,
            volume=new_config.general.sound_volume,
        )
        self._recorder.configure(
            sample_rate=new_config.audio.sample_rate,
            device_id=new_config.audio.device_id,
            max_seconds=new_config.audio.max_record_seconds,
            prewarm_stream=new_config.audio.prewarm_stream,
            pre_roll_ms=new_config.audio.pre_roll_ms,
        )
        self._preview_timer.setInterval(new_config.audio.preview_interval_ms)
        self._vad = VoiceActivityDetector(
            threshold=new_config.audio.vad_threshold,
            min_speech_ms=new_config.audio.min_speech_ms,
        )
        self._sensevoice_stt.update_config(new_config.stt)
        self._whisper_stt.update_config(new_config.stt)
        self._cloud_stt.update_config(new_config.stt)
        self._refiner.update_config(new_config.llm)
        self._local_llm_server.update_config(new_config.llm)
        self._injector.update_config(new_config.injection)
        self._hotkey.configure(
            dictation_key=new_config.hotkey.dictation_key,
            edit_command_key=new_config.hotkey.edit_command_key,
            cancel_key=new_config.hotkey.cancel_key,
            trigger_mode=new_config.hotkey.trigger_mode,
            hybrid_hold_ms=new_config.hotkey.hybrid_hold_ms,
        )
        self._emit_model_status()

        if (
            new_config.llm.enabled
            and new_config.llm.provider == "local"
            and new_config.llm.auto_start_local_server
        ):
            self.start_local_llm_async()

    def start_local_llm_async(self) -> None:
        """背景無黑窗啟動受管理的純 GPU 4B 潤稿伺服器。"""

        def _job() -> None:
            ok, msg = self._local_llm_server.start_if_configured(
                on_status=self.llm_status_changed.emit,
            )
            self.llm_status_changed.emit(f"{'🟢' if ok else '⚪'} {msg}")

        self._bg_executor.submit(_job)

    def stop_local_llm_server(self) -> None:
        self._local_llm_server.stop()
        self.llm_status_changed.emit("⚪ 已停止背景純 GPU 4B 潤稿伺服器")

    def toggle_llm_enabled(self, enabled: bool) -> None:
        updated = self.preferences.model_copy(deep=True)
        updated.llm.enabled = enabled
        self.apply_config(updated, persist=True, sync_autostart=False)
        mode_text = "已開啟 AI 潤稿" if enabled else "已切換為極速純轉錄模式"
        if self._pending_config is not None:
            mode_text += "（下次錄音生效）"
        self.toast_message.emit("info", mode_text)

    def toggle_pause(self) -> bool:
        with self._state_lock:
            if self._state not in ("idle", "paused", "recording"):
                self.toast_message.emit("info", "請先取消處理或等候完成")
                return self.is_paused
            return self._toggle_pause()

    def _toggle_pause(self) -> bool:
        if self._hotkey.is_paused:
            self._hotkey.resume()
            self._set_state("idle", "")
            self.toast_message.emit("info", "已恢復全域快捷鍵監聽")
            return False
        if self._recorder.is_recording:
            self.cancel_recording()
        self._hotkey.pause()
        self._set_state("paused", "已暫停監聽")
        self.toast_message.emit("info", "已暫停全域快捷鍵監聽")
        return True

    def pause_hotkeys(self) -> None:
        self._hotkey.pause()

    def resume_hotkeys(self) -> None:
        self._hotkey.resume()

    def unload_stt_model(self) -> None:
        self._whisper_stt.unload()
        self._sensevoice_stt.unload()
        self._local_llm_server.stop()
        self._emit_model_status()
        self.llm_status_changed.emit("⚪ 已釋放背景 4B 伺服器顯存")
        self.toast_message.emit("info", "已釋放語音與背景潤稿模型 GPU 顯存")

    def warmup_stt_async(self) -> None:
        def _job() -> None:
            try:
                engine = self._active_stt_engine()
                name = (
                    "SenseVoiceSmall ONNX"
                    if self.config.stt.engine == "sensevoice"
                    else self.config.stt.model_id
                )
                self.model_status_changed.emit(f"正在載入模型：{name}…")
                if self.config.audio.vad_enabled:
                    self._vad.warmup()
                engine.warmup()
                # 若主引擎為 GPU faster-whisper 且本機有 SenseVoice，預熱供零 GPU 即時預覽使用
                if (
                    self.config.stt.engine == "faster_whisper"
                    and self.config.audio.streaming_preview
                ):
                    try:
                        if is_sensevoice_downloaded()[0]:
                            self._sensevoice_stt.warmup()
                    except Exception as exc:
                        logger.warning("預覽模型預熱失敗，改用主引擎預覽：%s", exc)
                self._emit_model_status()
            except Exception as exc:
                logger.exception("預熱語音模型失敗")
                self.model_status_changed.emit(f"載入失敗：{exc}")
                self.toast_message.emit("error", f"語音模型載入失敗：{exc}")

        self._executor.submit(_job)

    def download_model_async(self, model_id: str) -> None:
        def _job() -> None:
            try:
                self.model_status_changed.emit(f"正在下載模型：{model_id}…")
                download_stt_model(model_id)
                self._emit_model_status()
                self.model_task_finished.emit(True, f"模型 {model_id} 下載完成")
            except Exception as exc:
                self._emit_model_status()
                self.model_task_finished.emit(False, f"下載 {model_id} 失敗：{exc}")

        self._executor.submit(_job)

    def benchmark_model_async(self, model_id: str) -> None:
        def _job() -> None:
            try:
                self.model_status_changed.emit(f"正在實測 {model_id}…")
                res = benchmark_stt_model(
                    model_id,
                    device=self.config.stt.device if self.config.stt.device != "auto" else "cuda",
                    compute_type=self.config.stt.compute_type,
                )
                self._emit_model_status()
                msg = (
                    f"{res.model_id}（{res.device} / {res.compute_type}）實測完成："
                    f"載入 {res.load_sec}s / 首跑 {res.cold_ms}ms / 熱機 {res.warm_ms}ms"
                )
                self.model_task_finished.emit(True, msg)
            except Exception as exc:
                self._emit_model_status()
                self.model_task_finished.emit(False, f"測速 {model_id} 失敗：{exc}")

        self._executor.submit(_job)

    def test_llm_connection(self) -> tuple[bool, str]:
        if self._pending_config is not None:
            return False, "目前錄音尚未處理完畢，請待新設定生效後再測試"
        return self._refiner.check_health()

    # ------------------------------------------------------------------
    # Streaming Preview（優先走 CPU SenseVoice，絕不在長錄音狂打 GPU 搶鎖）
    # ------------------------------------------------------------------
    def _select_preview_engine(self) -> SenseVoiceEngine | FasterWhisperEngine | None:
        if self.config.stt.engine == "openai_compatible":
            return None
        if self.config.stt.engine == "sensevoice":
            return self._sensevoice_stt if self._sensevoice_stt.is_loaded else None
        # 主引擎為 GPU faster-whisper 時，優先用 CPU SenseVoice 做零 GPU 預覽，避免卡頓與搶鎖
        if self._sensevoice_stt.is_loaded:
            return self._sensevoice_stt
        return self._whisper_stt if self._whisper_stt.is_loaded else None

    def _tick_streaming_preview(self) -> None:
        if (
            self.current_state != "recording"
            or not self.config.audio.streaming_preview
            or self._preview_busy
        ):
            return

        preview_engine = self._select_preview_engine()
        if preview_engine is None:
            return
        audio, total_ms = self._recorder.get_audio_snapshot(max_tail_seconds=5.0)
        if total_ms < 1200 or len(audio) == 0:
            return
        # 若無 CPU SenseVoice 而退回 GPU Whisper 預覽，長錄音超過 15 秒後自動暫停預覽避免操爆 GPU
        if preview_engine is self._whisper_stt and total_ms > 15_000:
            return

        epoch = self._recording_epoch
        self._preview_busy = True

        def _preview_job() -> None:
            try:
                if epoch != self._recording_epoch or self.current_state != "recording":
                    return
                res = preview_engine.transcribe(
                    audio,
                    sample_rate=self.config.audio.sample_rate,
                    language=self.config.stt.language,
                )
                if (
                    epoch == self._recording_epoch
                    and self.current_state == "recording"
                    and res.text
                ):
                    self.preview_text_changed.emit(res.text)
            except Exception:
                pass
            finally:
                self._preview_busy = False

        self._preview_executor.submit(_preview_job)

    # ------------------------------------------------------------------
    # Recording lifecycle (Dictation & Speak-to-Edit)
    # ------------------------------------------------------------------
    def _start_session(self) -> None:
        self._cancel.clear()
        if self.config.stt.engine == "openai_compatible":
            self._session_cloud = self._cloud_stt.snapshot()
        if self.config.llm.enabled or self._session_mode == "edit":
            self._session_refiner = self._refiner.snapshot()
        self._recorder.start()

    def _clear_session(self) -> None:
        self._selected_text_for_edit = ""
        self._session_cloud = None
        self._session_refiner = None

    def start_recording(self) -> None:
        with self._state_lock:
            if self._state != "idle" or self._pending_config is not None or self._closing:
                self._hotkey.set_recording_state(self._state == "recording")
                return
            self._recording_epoch += 1
            self._session_mode = "dictate"
            self._selected_text_for_edit = ""
            self._target_window = get_foreground_window_info()
            try:
                self._start_session()
            except Exception as exc:
                self._clear_session()
                logger.exception("啟動麥克風失敗")
                self._hotkey.set_recording_state(False)
                self.toast_message.emit("error", f"無法開啟麥克風：{exc}")
                return
            mode_label = "AI 潤稿" if self.config.llm.enabled else "極速轉錄"
            self._set_state("recording", mode_label)
            self._sounds.play("start")

    def start_edit_recording(self) -> None:
        """Speak-to-Edit：擷取目前選取文字後開始錄製改寫指令。"""
        with self._state_lock:
            if self._state != "idle" or self._pending_config is not None or self._closing:
                self._hotkey.set_recording_state(self._state == "recording")
                return
            target = get_foreground_window_info()
            selected, _, _ = self._injector.capture_selected_text(target)
            if not selected:
                self._hotkey.set_recording_state(False)
                self.toast_message.emit("warning", "請先選取要改寫的文字，再按語音改寫快捷鍵")
                return

            self._recording_epoch += 1
            self._session_mode = "edit"
            self._selected_text_for_edit = selected
            self._target_window = target
            try:
                self._start_session()
            except Exception as exc:
                self._clear_session()
                logger.exception("啟動麥克風失敗")
                self._hotkey.set_recording_state(False)
                self.toast_message.emit("error", f"無法開啟麥克風：{exc}")
                return
            self._set_state("recording", "AI 改寫")
            self._sounds.play("start")

    def cancel_recording(self) -> None:
        with self._state_lock:
            if self._state in ("loading", "transcribing", "refining"):
                self._cancel.set()
                self.state_changed.emit(self._state, "正在取消…")
                return
            if self._state != "recording":
                return
            self._recording_epoch += 1
            self._recorder.cancel()
            self._hotkey.set_recording_state(False)
            self._clear_session()
            self._set_state("idle", "")
        self._sounds.play("cancel")
        self.toast_message.emit("info", "已取消錄音")

    def stop_recording(self) -> None:
        with self._state_lock:
            if self._state != "recording":
                return
            self._recording_epoch += 1
            wall_ms = self._recorder.last_wall_duration_ms()
            mic_name = self._recorder.active_device_label
            audio, duration_ms = self._recorder.stop()
            self._hotkey.set_recording_state(False)
            self._hotkey.set_processing_cancel(self._cancel)
            target = self._target_window
            session_mode = self._session_mode
            selected_text = self._selected_text_for_edit
            self._selected_text_for_edit = ""
            self._set_state("transcribing", "準備辨識…")

        self._sounds.play("stop")
        self._executor.submit(
            self._process_audio,
            audio,
            duration_ms,
            wall_ms,
            mic_name,
            target,
            session_mode,
            selected_text,
        )

    def _check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise CancelledError

    def _transcribe_chunk(
        self, engine: STTEngine, audio: np.ndarray, initial_prompt: str
    ) -> STTResult:
        def transcribe() -> STTResult:
            self._check_cancelled()
            return engine.transcribe(
                audio,
                sample_rate=self.config.audio.sample_rate,
                initial_prompt=initial_prompt,
                language=self.config.stt.language,
            )

        try:
            return transcribe()
        except (httpx.TimeoutException, httpx.NetworkError):
            pass
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (502, 503, 504):
                raise
        return transcribe()

    def _process_audio(
        self,
        audio: np.ndarray,
        duration_ms: int,
        wall_ms: int,
        mic_name: str,
        target: ForegroundWindowInfo,
        session_mode: str,
        selected_text: str,
    ) -> None:
        stt_latency_ms = 0
        llm_latency_ms = 0
        raw_text = ""
        final_text = ""
        stt_model = (
            "sensevoice-small-int8"
            if self.config.stt.engine == "sensevoice"
            else self.config.stt.model_id
        )
        llm_model = ""
        profile_name = "speak_to_edit" if session_mode == "edit" else "default"

        def record(status: str, message: str) -> None:
            retention = min(
                self.config.privacy.history_retention_days,
                self.preferences.privacy.history_retention_days,
            )
            if not retention or self._closing or self._cancel.is_set():
                return
            try:
                self.database.add_transcription(
                    audio_duration_ms=duration_ms,
                    stt_latency_ms=stt_latency_ms,
                    llm_latency_ms=llm_latency_ms,
                    target_app=target.process_name,
                    profile_name=profile_name,
                    stt_engine=self.config.stt.engine,
                    stt_model=stt_model,
                    raw_text=raw_text,
                    final_text=final_text,
                    llm_model=llm_model,
                    status=status,
                    error_message=message,
                    retention_days=retention,
                )
                self.history_updated.emit()
            except Exception:
                logger.exception("轉錄歷史寫入失敗")
                self.toast_message.emit("warning", "轉錄歷史寫入失敗")

        def recover(message: str) -> None:
            if self._cancel.is_set():
                return
            if final_text or raw_text:
                self.recovery_available.emit(message, final_text or raw_text)
                message += "，請到「歷史紀錄」取回"
            self.toast_message.emit("warning", message)

        try:
            self._check_cancelled()
            if len(audio) == 0:
                if wall_ms >= 350:
                    msg = f"麥克風（{mic_name}）無音訊傳入，請檢查是否休眠／靜音或改選其他麥克風"
                    logger.warning("%s（wall_ms=%d）", msg, wall_ms)
                    self.toast_message.emit("warning", msg)
                return

            if duration_ms < self.config.audio.min_speech_ms:
                logger.info(
                    "錄音過短略過（%dms < %dms）", duration_ms, self.config.audio.min_speech_ms
                )
                return

            if self.config.audio.vad_enabled:
                vad_res = self._vad.process(audio, sample_rate=self.config.audio.sample_rate)
                if not vad_res.has_speech:
                    logger.info(
                        "VAD 未偵測到有效語音（duration=%dms, peak=%.5f, mic=%s）",
                        duration_ms,
                        float(np.max(np.abs(audio))),
                        mic_name,
                    )
                    self.toast_message.emit("warning", f"未偵測到有效語音（麥克風：{mic_name}）")
                    return
                speech_chunks = vad_res.chunks
            else:
                speech_chunks = group_speech_chunks([audio], self.config.audio.sample_rate)
            self._check_cancelled()

            entries = self.database.list_dictionary_entries(enabled_only=True)
            initial_prompt = build_stt_initial_prompt(
                entries,
                prefix=self.config.stt.initial_prompt_prefix,
            )

            engine = self._session_cloud or self._active_stt_engine()
            refiner = self._session_refiner or self._refiner
            if self.config.stt.engine == "openai_compatible":
                stt_model = self.config.stt.api_model
            if self.config.stt.engine != "openai_compatible" and not engine.is_loaded:
                self._set_state("loading", "載入語音模型中…")
            else:
                self._set_state("transcribing", "語音辨識中…")

            text_parts: list[str] = []
            failed = 0
            consecutive_errors = 0
            total_chunks = len(speech_chunks)
            for idx, chunk_audio in enumerate(speech_chunks, 1):
                self._check_cancelled()
                if total_chunks > 1:
                    self._set_state("transcribing", f"語音辨識中（{idx}/{total_chunks}）…")
                try:
                    stt_res = self._transcribe_chunk(engine, chunk_audio, initial_prompt)
                except CancelledError:
                    raise
                except Exception as exc:
                    self._check_cancelled()
                    logger.warning("第 %d 段辨識失敗：%s", idx, type(exc).__name__)
                    consecutive_errors += 1
                    failed += 1
                    text_parts.append(f"【第 {idx} 段辨識失敗】")
                    if consecutive_errors >= 2 or (
                        isinstance(exc, httpx.HTTPStatusError)
                        and exc.response.status_code in (401, 403, 429)
                    ):
                        if idx < total_chunks:
                            text_parts.append(f"【第 {idx + 1} 至 {total_chunks} 段未辨識】")
                            failed += total_chunks - idx
                        break
                    continue

                consecutive_errors = 0
                stt_latency_ms += stt_res.latency_ms
                stt_model = stt_res.model
                if stt_res.text.strip():
                    text_parts.append(stt_res.text.strip())
                elif total_chunks > 1:
                    failed += 1
                    text_parts.append(f"【第 {idx} 段無辨識結果】")

            self._check_cancelled()
            raw_text = " ".join(text_parts).strip()
            self._emit_model_status()
            self._check_cancelled()

            if failed:
                message = f"辨識不完整（{failed}/{total_chunks} 段），未自動貼上"
                if failed < total_chunks:
                    recover(message)
                else:
                    self.toast_message.emit("error", message)
                record("error", message)
                return

            if not raw_text:
                self.toast_message.emit("info", "未辨識出有效文字")
                return

            self._check_cancelled()
            glossary = build_llm_glossary(entries)
            warning_note = ""
            paste_override = "auto"

            if session_mode == "edit":
                self._set_state("refining", f"{self.config.llm.model} 改寫中…")
                self._check_cancelled()
                edit_res = refiner.edit_text(
                    selected_text,
                    raw_text,
                    glossary=glossary,
                    target_app=target.process_name,
                )
                self._check_cancelled()
                llm_latency_ms = edit_res.latency_ms
                llm_model = edit_res.model
                if edit_res.degraded:
                    self.toast_message.emit("warning", edit_res.reason or "AI 改寫失敗，未覆蓋原文")
                    return
                final_text = apply_replacements(edit_res.text, entries).strip()
            else:
                matched_profile = None
                if self.config.general.context_profiles_enabled:
                    profiles = self.database.list_app_profiles(enabled_only=True)
                    matched_profile = match_app_profile(target, profiles)
                    if matched_profile is not None:
                        profile_name = matched_profile.name
                        paste_override = matched_profile.paste_shortcut

                final_text = raw_text
                if self.config.llm.enabled:
                    label = (
                        f"{matched_profile.name}潤稿中…"
                        if matched_profile is not None
                        else f"{self.config.llm.model} 潤稿中…"
                    )
                    self._set_state("refining", label)
                    llm_res = refiner.refine(
                        raw_text,
                        cancelled=self._cancel.is_set,
                        on_progress=lambda i, n: self._set_state("refining", f"潤稿中（{i}/{n}）…"),
                        glossary=glossary,
                        target_app=target.process_name,
                        strength_override=(
                            matched_profile.llm_strength if matched_profile is not None else None
                        ),
                        custom_prompt_override=(
                            matched_profile.custom_prompt if matched_profile is not None else ""
                        ),
                    )
                    llm_latency_ms = llm_res.latency_ms
                    llm_model = llm_res.model
                    final_text = llm_res.text
                    if llm_res.degraded and llm_res.reason:
                        warning_note = llm_res.reason

                final_text = apply_replacements(final_text, entries).strip()

            if not final_text:
                return

            with self._state_lock:
                self._hotkey.set_processing_cancel(None)
                self._check_cancelled()
                self._set_state("injecting", "貼上中…")
            inj_res = self._injector.inject(final_text, target, paste_override=paste_override)

            status = "ok"
            error_msg = warning_note
            if not inj_res.success:
                status = "copied_only" if inj_res.copied_only else "error"
                error_msg = inj_res.message or warning_note

            record(status, error_msg)

            total_ms = stt_latency_ms + llm_latency_ms
            preview = final_text.replace("\n", " ")
            if len(preview) > 26:
                preview = preview[:26] + "…"
            time_tag = f"{total_ms}ms" if total_ms < 1000 else f"{total_ms / 1000.0:.2f}s"

            if not inj_res.success:
                if inj_res.copied_only:
                    self.toast_message.emit("warning", inj_res.message)
                else:
                    recover(inj_res.message or "未貼上文字")
            elif warning_note:
                self.toast_message.emit("warning", f"{warning_note}（{time_tag}）")
            else:
                self.toast_message.emit("done", f"{preview}（{time_tag}）")

        except CancelledError:
            self.toast_message.emit("info", "已取消處理")
        except Exception as exc:
            if not self._cancel.is_set():
                logger.exception("語音處理管線發生錯誤")
                recover(f"處理失敗：{exc}")
                record("error", str(exc))
        finally:
            with self._state_lock:
                self._hotkey.set_processing_cancel(None)
                self._clear_session()
                self._set_state("idle", "")
