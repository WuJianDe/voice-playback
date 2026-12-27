"""麥克風即時錄音與輸入裝置管理（支援常駐預熱環形緩衝，零延遲開錄且不吃首字）。"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AudioDeviceInfo:
    id: str
    index: int
    name: str
    is_default: bool
    channels: int
    sample_rate: float


def refresh_audio_backend() -> None:
    """重新初始化 PortAudio，使 Windows 熱插拔 USB／藍牙麥克風能立即生效。"""
    try:
        sd._terminate()
        sd._initialize()
    except Exception as exc:
        logger.warning("重新初始化音訊後端失敗: %s", exc)


def list_input_devices(*, refresh: bool = False) -> list[AudioDeviceInfo]:
    """列出系統可用的麥克風輸入裝置（以預設 Host API 為主避免重複）。"""
    if refresh:
        refresh_audio_backend()
    devices = sd.query_devices()
    try:
        default_in_idx = int(sd.default.device[0])
    except Exception:
        default_in_idx = -1
    default_hostapi = None
    if 0 <= default_in_idx < len(devices):
        default_hostapi = devices[default_in_idx].get("hostapi")

    result: list[AudioDeviceInfo] = []
    seen_names: set[str] = set()
    for idx, dev in enumerate(devices):
        if int(dev.get("max_input_channels", 0)) <= 0:
            continue
        if default_hostapi is not None and dev.get("hostapi") != default_hostapi:
            continue
        name = str(dev.get("name", f"Device {idx}")).strip()
        if name in seen_names:
            continue
        seen_names.add(name)
        result.append(
            AudioDeviceInfo(
                id=str(idx),
                index=idx,
                name=name,
                is_default=(idx == default_in_idx),
                channels=int(dev.get("max_input_channels", 1)),
                sample_rate=float(dev.get("default_samplerate", 16000.0)),
            )
        )
    return result


def resolve_device_index(device_id: str) -> int | None:
    """將設定中的 device_id（'default'、裝置索引或名稱）解析為 sounddevice 索引。"""
    cleaned = device_id.strip()
    if not cleaned or cleaned.lower() == "default":
        return None
    if cleaned.isdigit():
        return int(cleaned)
    for dev in list_input_devices():
        if dev.name.lower() == cleaned.lower():
            return dev.index
    return None


class AudioRecorder:
    """以 16kHz Mono float32 擷取麥克風串流，支援常駐預熱環形緩衝達成 <1ms 開錄。"""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        device_id: str = "default",
        max_seconds: int = 600,
        prewarm_stream: bool = True,
        pre_roll_ms: int = 180,
        on_level: Callable[[float], None] | None = None,
        on_max_duration: Callable[[], None] | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.device_id = device_id
        self.max_seconds = max_seconds
        self.prewarm_stream = prewarm_stream
        self.pre_roll_ms = pre_roll_ms
        self._on_level = on_level
        self._on_max_duration = on_max_duration

        self._chunk_ms = 30
        self._lock = threading.Lock()
        self._pre_roll: deque[np.ndarray] = deque(maxlen=max(1, pre_roll_ms // self._chunk_ms))
        self._chunks: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._recording = False
        self._started_at = 0.0
        self._max_triggered = False
        self._callbacks_in_session = 0
        self._total_callbacks = 0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    @property
    def active_device_label(self) -> str:
        """回傳目前實際選中的麥克風名稱（供錯誤提示顯示）。"""
        try:
            idx = resolve_device_index(self.device_id)
            if idx is None:
                idx = int(sd.default.device[0])
            if idx >= 0:
                dev = sd.query_devices(idx)
                return str(dev.get("name", self.device_id))
        except Exception:
            pass
        return self.device_id or "default"

    def configure(
        self,
        *,
        sample_rate: int,
        device_id: str,
        max_seconds: int,
        prewarm_stream: bool,
        pre_roll_ms: int,
    ) -> None:
        need_reopen = (
            sample_rate != self.sample_rate
            or device_id != self.device_id
            or prewarm_stream != self.prewarm_stream
        )
        with self._lock:
            self.sample_rate = sample_rate
            self.device_id = device_id
            self.max_seconds = max_seconds
            self.prewarm_stream = prewarm_stream
            self.pre_roll_ms = pre_roll_ms
            self._pre_roll = deque(maxlen=max(1, pre_roll_ms // self._chunk_ms))
        if need_reopen and not self.is_recording:
            self.close()
            if prewarm_stream:
                self.prewarm()

    def _open_stream_locked(self) -> None:
        if self._stream is not None:
            return
        device_idx = resolve_device_index(self.device_id)
        stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            device=device_idx,
            blocksize=int(self.sample_rate * (self._chunk_ms / 1000.0)),
            callback=self._audio_callback,
        )
        stream.start()
        self._stream = stream

    def prewarm(self) -> None:
        """預先開啟麥克風常駐串流，讓按下快捷鍵時 0ms 開錄且保留前置音訊。"""
        if not self.prewarm_stream:
            return
        with self._lock:
            try:
                self._open_stream_locked()
            except Exception as exc:
                logger.warning("預熱麥克風串流失敗，將於錄音時改為按需開啟: %s", exc)

    def start(self) -> None:
        with self._lock:
            if self._recording:
                return
            self._max_triggered = False
            if self._stream is None:
                self._open_stream_locked()
                self._chunks = []
            else:
                # 帶入環形緩衝中的最後 ~180ms 語音，避免講出第一個字被切掉
                self._chunks = list(self._pre_roll) if self.pre_roll_ms > 0 else []
            self._callbacks_in_session = 0
            self._recording = True
            self._started_at = time.monotonic()

    def _audio_callback(
        self,
        indata: np.ndarray,
        frames: int,
        time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        del frames, time_info
        if status:
            logger.debug("Audio input status: %s", status)

        chunk = indata[:, 0].copy()
        should_stop = False
        emit_level = False

        with self._lock:
            self._total_callbacks += 1
            if self.pre_roll_ms > 0:
                self._pre_roll.append(chunk)
            if not self._recording:
                return
            self._callbacks_in_session += 1
            self._chunks.append(chunk)
            emit_level = self._on_level is not None
            elapsed = time.monotonic() - self._started_at
            if elapsed >= self.max_seconds and not self._max_triggered:
                self._max_triggered = True
                should_stop = True

        if emit_level and self._on_level is not None:
            rms = float(np.sqrt(np.mean(np.square(chunk)))) if len(chunk) else 0.0
            level = min(1.0, rms * 12.0)
            try:
                self._on_level(level)
            except Exception:
                pass

        if should_stop and self._on_max_duration is not None:
            threading.Thread(target=self._on_max_duration, daemon=True).start()

    def get_audio_snapshot(self, max_tail_seconds: float = 6.0) -> tuple[np.ndarray, int]:
        """以 O(1) 方式只複製最後數秒音訊片段，避免長錄音每秒拼接整段緩衝造成卡頓。"""
        with self._lock:
            if not self._recording or not self._chunks:
                return np.zeros(0, dtype=np.float32), 0
            total_chunks = len(self._chunks)
            max_tail_chunks = max(1, int(max_tail_seconds * 1000.0 / self._chunk_ms) + 2)
            tail_copy = list(self._chunks[-max_tail_chunks:])

        total_ms = total_chunks * self._chunk_ms
        audio = np.concatenate(tail_copy).astype(np.float32, copy=False)
        max_samples = int(max_tail_seconds * self.sample_rate)
        if len(audio) > max_samples:
            audio = audio[-max_samples:]
        return audio, total_ms

    def stop(self, *, discard: bool = False) -> tuple[np.ndarray, int]:
        """停止錄音並回傳音訊與時長；若串流無資料則改用 abort 避免卡死。"""
        stream_to_close: sd.InputStream | None = None
        had_callbacks = False
        with self._lock:
            self._recording = False
            chunks = self._chunks
            self._chunks = []
            had_callbacks = self._callbacks_in_session > 0 or self._total_callbacks > 0
            # 若整個錄音過程完全沒收到任何回呼（麥克風休眠／斷線），強制重置串流
            if not self.prewarm_stream or self._callbacks_in_session == 0:
                stream_to_close = self._stream
                self._stream = None
                self._pre_roll.clear()
                self._total_callbacks = 0

        if stream_to_close is not None:
            try:
                if had_callbacks:
                    stream_to_close.stop()
                else:
                    stream_to_close.abort()
                stream_to_close.close()
            except Exception as exc:
                logger.warning("關閉音訊串流時發生例外: %s", exc)
            # 若整個錄音完全無回呼（熱插拔／裝置掉線），重整 PortAudio 讓下一次自動抓到最新裝置
            if not had_callbacks:
                refresh_audio_backend()

        if discard or not chunks:
            return np.zeros(0, dtype=np.float32), 0

        audio = np.concatenate(chunks).astype(np.float32, copy=False)
        duration_ms = int(len(audio) / self.sample_rate * 1000)
        return audio, duration_ms

    def last_wall_duration_ms(self) -> int:
        with self._lock:
            if self._started_at <= 0:
                return 0
            return int((time.monotonic() - self._started_at) * 1000)

    def cancel(self) -> None:
        """中止錄音並丟棄所有已擷取音訊。"""
        self.stop(discard=True)

    def close(self) -> None:
        """徹底關閉常駐麥克風串流（用於結束程式或切換裝置）。"""
        with self._lock:
            self._recording = False
            self._chunks = []
            self._pre_roll.clear()
            had_callbacks = self._total_callbacks > 0
            self._total_callbacks = 0
            stream = self._stream
            self._stream = None

        if stream is not None:
            try:
                if had_callbacks:
                    stream.stop()
                else:
                    stream.abort()
                stream.close()
            except Exception as exc:
                logger.warning("關閉常駐麥克風串流時發生例外: %s", exc)


def probe_input_device(device_id: str = "default", duration_sec: float = 0.6) -> tuple[bool, str]:
    """快速測試指定麥克風是否真的有送出音訊資料並回報峰值音量。"""
    chunks: list[np.ndarray] = []
    idx = resolve_device_index(device_id)
    stream: sd.InputStream | None = None
    try:
        stream = sd.InputStream(
            device=idx,
            samplerate=16000,
            channels=1,
            dtype="float32",
            blocksize=480,
            callback=lambda ind, _f, _t, _st: chunks.append(ind[:, 0].copy()),
        )
        stream.start()
        time.sleep(duration_sec)
        if chunks:
            stream.stop()
        else:
            stream.abort()
        stream.close()
        stream = None
    except Exception as exc:
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass
        return False, f"無法開啟麥克風：{exc}"

    if not chunks:
        return False, "沒有收到任何音訊資料（請檢查麥克風是否休眠、靜音或重插接收器）"
    arr = np.concatenate(chunks)
    peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
    if peak < 1e-5:
        return False, "麥克風已連線但訊號為完全靜音（請檢查硬體靜音鍵或 Windows 隱私權限）"
    return True, f"收音正常（收到 {len(arr)} 取樣，峰值 {peak * 100:.1f}%）"
