"""Windows CUDA / cuDNN 動態連結庫路徑註冊工具。

在載入 ctranslate2 或 faster-whisper 之前呼叫 register_cuda_dll_directories()，
可將虛擬環境中 nvidia-cublas-cu12 / nvidia-cudnn-cu12 / nvidia-cuda-runtime-cu12
的 bin 目錄加入 Windows DLL 搜尋路徑，避免 RTX 50 系列常見的 cublas64_12.dll 缺失錯誤。
"""

from __future__ import annotations

import os
import site
import sys
from pathlib import Path

_DLL_HANDLES: list[object] = []


def _candidate_nvidia_bin_dirs() -> list[Path]:
    roots: list[Path] = []
    try:
        roots.extend(Path(p) for p in site.getsitepackages())
    except Exception:
        pass
    if sys.prefix:
        roots.append(Path(sys.prefix) / "Lib" / "site-packages")

    seen: set[Path] = set()
    bin_dirs: list[Path] = []
    for root in roots:
        nvidia_dir = root / "nvidia"
        if not nvidia_dir.is_dir():
            continue
        for pkg_dir in sorted(nvidia_dir.iterdir()):
            bin_dir = pkg_dir / "bin"
            if bin_dir.is_dir():
                resolved = bin_dir.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    bin_dirs.append(resolved)
    return bin_dirs


def register_cuda_dll_directories() -> list[Path]:
    """註冊虛擬環境中的 NVIDIA CUDA/cuDNN DLL 目錄並回傳已註冊路徑清單。"""
    if sys.platform != "win32":
        return []

    registered: list[Path] = []
    current_path = os.environ.get("PATH", "")
    path_entries = [p for p in current_path.split(os.pathsep) if p]
    lowered = {p.lower() for p in path_entries}

    for bin_dir in _candidate_nvidia_bin_dirs():
        bin_str = str(bin_dir)
        if hasattr(os, "add_dll_directory"):
            try:
                _DLL_HANDLES.append(os.add_dll_directory(bin_str))
            except OSError:
                pass
        if bin_str.lower() not in lowered:
            path_entries.insert(0, bin_str)
            lowered.add(bin_str.lower())
        registered.append(bin_dir)

    if registered:
        os.environ["PATH"] = os.pathsep.join(path_entries)
    return registered
