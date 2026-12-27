"""Feature 3 (v3.0.0): CS 1.6 Sound Studio — Universal Audio Decoder (WAV + Native Win7-11 Media Foundation
MP3/M4A/WMA/MP4 + optional ffmpeg OGG/FLAC) -> Strict GoldSrc PCM Mono 22050/11025 Hz WAV + Trim + Normalize + Waveform!

Also provides native Win7-11 Media Foundation video frame decoding for Feature 9 (MP4/WMV/AVI -> Sprite).
"""

from __future__ import annotations

import ctypes
import math
import platform
import shutil
import struct
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw
from scipy import signal
from scipy.io import wavfile

from sparta_studio.app_info import atomic_write_bytes


GOLDSRC_SOUND_PRESETS: dict[str, dict[str, Any]] = {
    "roundsound": {
        "name_ru": "Музыка конца раунда",
        "sample_rate": 22050,
        "bits": 16,
        "normalize_db": -1.5,
        "fade_in_ms": 200,
        "fade_out_ms": 800,
        "max_sec": 7.0,
        "hint_ru": "Первые 7 секунд, 22050 Гц, 16 бит, ровная громкость, мягкое начало и затухание.",
    },
    "weapon_sfx": {
        "name_ru": "Оружие и интерфейс",
        "sample_rate": 22050,
        "bits": 16,
        "normalize_db": -1.0,
        "fade_in_ms": 0,
        "fade_out_ms": 20,
        "max_sec": 0.0,
        "hint_ru": "Лучшее качество для выстрелов, ножа, Headshot и меню: 22050 Гц, 16 бит, весь отрезок.",
    },
    "fastdl_lite": {
        "name_ru": "Лёгкий файл для FastDL",
        "sample_rate": 11025,
        "bits": 8,
        "normalize_db": -2.0,
        "fade_in_ms": 50,
        "fade_out_ms": 250,
        "max_sec": 0.0,
        "hint_ru": "Вес в 4 раза меньше: 11025 Гц, 8 бит. Для длинных приветствий и радиокоманд.",
    },
}


# ---------------------------------------------------------------------------
# Native Windows 7 SP1 - 11 Media Foundation Decoder (0 External Dependencies!)
# ---------------------------------------------------------------------------

if platform.system() == "Windows":
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, s: str) -> "_GUID":
            u = uuid.UUID(s)
            return cls(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))

    _MF_MT_MAJOR_TYPE = _GUID.from_str("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
    _MF_MT_SUBTYPE = _GUID.from_str("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
    _MFMediaType_Audio = _GUID.from_str("73647561-0000-0010-8000-00aa00389b71")
    _MFAudioFormat_PCM = _GUID.from_str("00000001-0000-0010-8000-00aa00389b71")
    _MF_MT_AUDIO_NUM_CHANNELS = _GUID.from_str("37e48bf5-645e-4c5b-89de-ada9e29b696a")
    _MF_MT_AUDIO_SAMPLES_PER_SEC = _GUID.from_str("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
    _MF_MT_AUDIO_BITS_PER_SAMPLE = _GUID.from_str("f2deb57f-40fa-4764-aa33-ed4f2d1ff669")

    _MFMediaType_Video = _GUID.from_str("73646976-0000-0010-8000-00aa00389b71")
    _MFVideoFormat_RGB32 = _GUID.from_str("00000016-0000-0010-8000-00aa00389b71")
    _MF_MT_FRAME_SIZE = _GUID.from_str("1652c33d-d6b2-4012-b834-72030849a37d")
    _MF_MT_DEFAULT_STRIDE = _GUID.from_str("644b4e48-1e02-4516-b0eb-c01ca9d49ac6")
    _MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING = _GUID.from_str("fb394f3d-ccf1-42ee-bbb3-f9b845d5681d")

    def _mf_vtbl(ptr: ctypes.c_void_p, idx: int, restype: Any, *argtypes: Any):
        vtbl_p = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl_p[idx])

    def _mf_release(ptr: ctypes.c_void_p | None) -> None:
        if ptr and ptr.value:
            try:
                _mf_vtbl(ptr, 2, ctypes.c_ulong)(ptr)
            except Exception:
                pass


def _decode_audio_via_media_foundation(path: Path) -> tuple[np.ndarray, int, int]:
    """Decode MP3 / M4A / AAC / WMA / WAV / MP4 audio natively on Windows 7 SP1–11 using Media Foundation."""
    if platform.system() != "Windows":
        raise RuntimeError("Media Foundation доступен только на Windows.")
    from ctypes import wintypes

    mfplat = ctypes.windll.mfplat
    mfrw = ctypes.windll.mfreadwrite
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0)
    if mfplat.MFStartup(0x00020070, 0) != 0:
        raise RuntimeError("Не удалось инициализировать Windows Media Foundation.")

    reader = ctypes.c_void_p()
    mt = ctypes.c_void_p()
    cur_mt = ctypes.c_void_p()
    try:
        hr = mfrw.MFCreateSourceReaderFromURL(str(path), None, ctypes.byref(reader))
        if hr != 0 or not reader.value:
            raise RuntimeError(f"Media Foundation не смог открыть '{path.name}' (hr=0x{hr & 0xFFFFFFFF:08X}).")
        if mfplat.MFCreateMediaType(ctypes.byref(mt)) != 0:
            raise RuntimeError("MFCreateMediaType failed.")

        # Request uncompressed PCM 16-bit audio
        _mf_vtbl(mt, 24, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))(
            mt, ctypes.byref(_MF_MT_MAJOR_TYPE), ctypes.byref(_MFMediaType_Audio)
        )
        _mf_vtbl(mt, 24, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))(
            mt, ctypes.byref(_MF_MT_SUBTYPE), ctypes.byref(_MFAudioFormat_PCM)
        )
        # SetUINT32 = index 21 on IMFAttributes: ask for 16-bit PCM cleanly
        _mf_vtbl(mt, 21, ctypes.HRESULT, ctypes.POINTER(_GUID), wintypes.UINT)(
            mt, ctypes.byref(_MF_MT_AUDIO_BITS_PER_SAMPLE), 16
        )
        hr_s = _mf_vtbl(reader, 7, ctypes.HRESULT, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)(
            reader, 0xFFFFFFFD, None, mt
        )
        if hr_s != 0:
            # Retry without forcing bits-per-sample (some 8-bit WAVs prefer native 8-bit)
            _mf_release(mt)
            mt = ctypes.c_void_p()
            mfplat.MFCreateMediaType(ctypes.byref(mt))
            _mf_vtbl(mt, 24, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))(
                mt, ctypes.byref(_MF_MT_MAJOR_TYPE), ctypes.byref(_MFMediaType_Audio)
            )
            _mf_vtbl(mt, 24, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))(
                mt, ctypes.byref(_MF_MT_SUBTYPE), ctypes.byref(_MFAudioFormat_PCM)
            )
            hr_s2 = _mf_vtbl(reader, 7, ctypes.HRESULT, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)(
                reader, 0xFFFFFFFD, None, mt
            )
            if hr_s2 != 0:
                raise RuntimeError(f"Формат аудио '{path.name}' не поддерживается кодеком Windows (hr=0x{hr_s2 & 0xFFFFFFFF:08X}).")

        if _mf_vtbl(reader, 6, ctypes.HRESULT, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(
            reader, 0xFFFFFFFD, ctypes.byref(cur_mt)
        ) != 0:
            raise RuntimeError("GetCurrentMediaType failed.")

        ch = wintypes.UINT(1)
        sr = wintypes.UINT(22050)
        bps = wintypes.UINT(16)
        _mf_vtbl(cur_mt, 7, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(wintypes.UINT))(
            cur_mt, ctypes.byref(_MF_MT_AUDIO_NUM_CHANNELS), ctypes.byref(ch)
        )
        _mf_vtbl(cur_mt, 7, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(wintypes.UINT))(
            cur_mt, ctypes.byref(_MF_MT_AUDIO_SAMPLES_PER_SEC), ctypes.byref(sr)
        )
        _mf_vtbl(cur_mt, 7, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(wintypes.UINT))(
            cur_mt, ctypes.byref(_MF_MT_AUDIO_BITS_PER_SAMPLE), ctypes.byref(bps)
        )

        chunks: list[bytes] = []
        read_fn = _mf_vtbl(
            reader, 9, ctypes.HRESULT,
            wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(ctypes.c_longlong), ctypes.POINTER(ctypes.c_void_p),
        )
        # Hard safety cap (~120 MB raw PCM ~ 11 minutes stereo 44.1kHz)
        total_b = 0
        while total_b < 120 * 1024 * 1024:
            s_idx = wintypes.DWORD()
            flags = wintypes.DWORD()
            ts = ctypes.c_longlong()
            sample = ctypes.c_void_p()
            hr_r = read_fn(reader, 0xFFFFFFFD, 0, ctypes.byref(s_idx), ctypes.byref(flags), ctypes.byref(ts), ctypes.byref(sample))
            if hr_r != 0 or (flags.value & 2):  # MF_SOURCE_READERF_ENDOFSTREAM
                break
            if sample.value:
                buf = ctypes.c_void_p()
                try:
                    if _mf_vtbl(sample, 41, ctypes.HRESULT, ctypes.POINTER(ctypes.c_void_p))(sample, ctypes.byref(buf)) == 0 and buf.value:
                        p_dat = ctypes.c_void_p()
                        max_l = wintypes.DWORD()
                        cur_l = wintypes.DWORD()
                        if _mf_vtbl(buf, 3, ctypes.HRESULT, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD))(
                            buf, ctypes.byref(p_dat), ctypes.byref(max_l), ctypes.byref(cur_l)
                        ) == 0:
                            if cur_l.value > 0 and p_dat.value:
                                chunks.append(ctypes.string_at(p_dat.value, cur_l.value))
                                total_b += cur_l.value
                            _mf_vtbl(buf, 4, ctypes.HRESULT)(buf)
                finally:
                    _mf_release(buf)
                    _mf_release(sample)

        raw = b"".join(chunks)
        if not raw:
            raise RuntimeError(f"В файле '{path.name}' не найдено аудио-данных.")

        n_ch = max(1, int(ch.value))
        s_rate = max(4000, int(sr.value))
        bits = int(bps.value)
        if bits == 8:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif bits == 32:
            arr = np.frombuffer(raw[: (len(raw) // 4) * 4], dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            arr = np.frombuffer(raw[: (len(raw) // 2) * 2], dtype=np.int16).astype(np.float32) / 32768.0
        if n_ch > 1:
            n_frames = len(arr) // n_ch
            arr = arr[: n_frames * n_ch].reshape(n_frames, n_ch).mean(axis=1)
        return arr.astype(np.float32), s_rate, n_ch
    finally:
        _mf_release(cur_mt)
        _mf_release(mt)
        _mf_release(reader)
        mfplat.MFShutdown()


def decode_video_frames_media_foundation(
    path: Path,
    start_sec: float = 0.0,
    end_sec: float = 3.0,
    num_frames: int = 16,
) -> list[Image.Image]:
    """Decode RGB video frames from MP4 / WMV / AVI / MOV natively on Win7 SP1–11 via Media Foundation."""
    if platform.system() != "Windows":
        raise RuntimeError("Media Foundation доступен только на Windows.")
    from ctypes import wintypes

    mfplat = ctypes.windll.mfplat
    mfrw = ctypes.windll.mfreadwrite
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0)
    if mfplat.MFStartup(0x00020070, 0) != 0:
        raise RuntimeError("Не удалось инициализировать Windows Media Foundation.")

    attrs = ctypes.c_void_p()
    reader = ctypes.c_void_p()
    mt = ctypes.c_void_p()
    cur_mt = ctypes.c_void_p()
    try:
        if mfplat.MFCreateAttributes(ctypes.byref(attrs), 1) == 0 and attrs.value:
            _mf_vtbl(attrs, 21, ctypes.HRESULT, ctypes.POINTER(_GUID), wintypes.UINT)(
                attrs, ctypes.byref(_MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING), 1
            )
        hr = mfrw.MFCreateSourceReaderFromURL(str(path), attrs if attrs.value else None, ctypes.byref(reader))
        if hr != 0 or not reader.value:
            raise RuntimeError(f"Media Foundation не смог открыть видео '{path.name}' (hr=0x{hr & 0xFFFFFFFF:08X}).")

        if mfplat.MFCreateMediaType(ctypes.byref(mt)) != 0:
            raise RuntimeError("MFCreateMediaType failed.")
        _mf_vtbl(mt, 24, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))(
            mt, ctypes.byref(_MF_MT_MAJOR_TYPE), ctypes.byref(_MFMediaType_Video)
        )
        _mf_vtbl(mt, 24, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))(
            mt, ctypes.byref(_MF_MT_SUBTYPE), ctypes.byref(_MFVideoFormat_RGB32)
        )
        # First video stream = 0xFFFFFFFC
        hr_s = _mf_vtbl(reader, 7, ctypes.HRESULT, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)(
            reader, 0xFFFFFFFC, None, mt
        )
        if hr_s != 0:
            raise RuntimeError(f"Видеокодек '{path.name}' не поддерживается Media Foundation (hr=0x{hr_s & 0xFFFFFFFF:08X}).")

        if _mf_vtbl(reader, 6, ctypes.HRESULT, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(
            reader, 0xFFFFFFFC, ctypes.byref(cur_mt)
        ) != 0:
            raise RuntimeError("GetCurrentMediaType video failed.")

        packed_sz = ctypes.c_uint64(0)
        _mf_vtbl(cur_mt, 8, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_uint64))(
            cur_mt, ctypes.byref(_MF_MT_FRAME_SIZE), ctypes.byref(packed_sz)
        )
        vw = int((packed_sz.value >> 32) & 0xFFFFFFFF)
        vh = int(packed_sz.value & 0xFFFFFFFF)
        if vw <= 0 or vh <= 0 or vw > 4096 or vh > 4096:
            raise RuntimeError(f"Некорректный размер видеокадра: {vw}×{vh}")

        stride_u = wintypes.UINT(0)
        hr_st = _mf_vtbl(cur_mt, 7, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(wintypes.UINT))(
            cur_mt, ctypes.byref(_MF_MT_DEFAULT_STRIDE), ctypes.byref(stride_u)
        )
        stride = ctypes.c_int32(stride_u.value).value if hr_st == 0 and stride_u.value != 0 else vw * 4

        t_start = max(0.0, float(start_sec))
        t_end = max(t_start + 0.1, float(end_sec))
        n_want = max(1, min(32, int(num_frames)))
        targets_hns = [int(round((t_start + (t_end - t_start) * (i / float(max(1, n_want - 1)))) * 1e7)) for i in range(n_want)] if n_want > 1 else [int(round(t_start * 1e7))]

        read_fn = _mf_vtbl(
            reader, 9, ctypes.HRESULT,
            wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(ctypes.c_longlong), ctypes.POINTER(ctypes.c_void_p),
        )
        frames: list[Image.Image] = []
        next_ti = 0
        last_im: Image.Image | None = None

        while next_ti < len(targets_hns):
            s_idx = wintypes.DWORD()
            flags = wintypes.DWORD()
            ts = ctypes.c_longlong()
            sample = ctypes.c_void_p()
            hr_r = read_fn(reader, 0xFFFFFFFC, 0, ctypes.byref(s_idx), ctypes.byref(flags), ctypes.byref(ts), ctypes.byref(sample))
            if hr_r != 0 or (flags.value & 2):
                break
            if sample.value:
                try:
                    if ts.value + 200000 >= targets_hns[next_ti]:
                        buf = ctypes.c_void_p()
                        try:
                            if _mf_vtbl(sample, 41, ctypes.HRESULT, ctypes.POINTER(ctypes.c_void_p))(sample, ctypes.byref(buf)) == 0 and buf.value:
                                p_dat = ctypes.c_void_p()
                                max_l = wintypes.DWORD()
                                cur_l = wintypes.DWORD()
                                if _mf_vtbl(buf, 3, ctypes.HRESULT, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD))(
                                    buf, ctypes.byref(p_dat), ctypes.byref(max_l), ctypes.byref(cur_l)
                                ) == 0:
                                    abs_st = abs(stride)
                                    need = abs_st * vh
                                    if cur_l.value >= need and p_dat.value:
                                        raw = ctypes.string_at(p_dat.value, need)
                                        arr = np.frombuffer(raw, dtype=np.uint8).reshape(vh, abs_st)[:, : vw * 4].reshape(vh, vw, 4)
                                        if stride < 0:
                                            arr = arr[::-1]
                                        # MF RGB32 is BGRA in memory -> convert to RGBA with full alpha
                                        rgba = np.empty((vh, vw, 4), dtype=np.uint8)
                                        rgba[..., 0] = arr[..., 2]
                                        rgba[..., 1] = arr[..., 1]
                                        rgba[..., 2] = arr[..., 0]
                                        rgba[..., 3] = 255
                                        last_im = Image.fromarray(rgba, mode="RGBA")
                                        while next_ti < len(targets_hns) and ts.value + 200000 >= targets_hns[next_ti]:
                                            frames.append(last_im.copy())
                                            next_ti += 1
                                    _mf_vtbl(buf, 4, ctypes.HRESULT)(buf)
                        finally:
                            _mf_release(buf)
                finally:
                    _mf_release(sample)

        if not frames and last_im is not None:
            frames.append(last_im)
        if not frames:
            raise RuntimeError("Не удалось извлечь кадры из видео в указанном интервале времени.")
        return frames
    finally:
        _mf_release(cur_mt)
        _mf_release(mt)
        _mf_release(reader)
        _mf_release(attrs)
        mfplat.MFShutdown()


# ---------------------------------------------------------------------------
# Universal Audio Loader, GoldSrc WAV Inspector & Batch Processor
# ---------------------------------------------------------------------------

def inspect_goldsrc_wav(wav_path: str | Path) -> dict[str, Any]:
    """Audit any .wav file for strict Counter-Strike 1.6 GoldSrc compatibility."""
    p = Path(wav_path).resolve()
    issues: list[str] = []
    if not p.is_file():
        return {"ok": False, "path": str(p), "issues": ["Файл не найден"]}

    size_b = p.stat().st_size
    try:
        with wave.open(str(p), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            nf = wf.getnframes()
            ct = wf.getcomptype()
            dur = nf / float(max(1, sr))
    except Exception as exc:
        return {
            "ok": False,
            "path": str(p),
            "size": size_b,
            "channels": 0,
            "sample_rate": 0,
            "bits": 0,
            "duration_sec": 0.0,
            "issues": [f"Не стандартный PCM WAV ({exc}) — в CS 1.6 будет тишина!"],
        }

    bits = sw * 8
    if ct != "NONE":
        issues.append(f"Сжатый кодек {ct} вместо PCM (в CS 1.6 не проиграется)")
    if ch != 1:
        issues.append(f"Stereo ({ch} кан.) вместо Mono — для 3D/env звуков CS 1.6 нужен Mono")
    if bits not in (8, 16):
        issues.append(f"{bits}-bit вместо 8/16-bit PCM (в CS 1.6 будет хрип или тишина!)")
    if sr not in (11025, 22050):
        if sr > 22050:
            issues.append(f"Частота {sr} Hz > 22050 Hz (GoldSrc часто сбрасывает или играет замедленно!)")
        else:
            issues.append(f"Нестандартная частота {sr} Hz (рекомендуется 22050 Hz или 11025 Hz)")
    if size_b > 2 * 1024 * 1024:
        issues.append(f"Большой вес для FastDL ({size_b / (1024 * 1024):.2f} МБ)")

    return {
        "ok": len(issues) == 0,
        "path": str(p),
        "size": size_b,
        "channels": ch,
        "sample_rate": sr,
        "bits": bits,
        "duration_sec": round(dur, 2),
        "issues": issues,
    }


def decode_audio_file(path: str | Path) -> dict[str, Any]:
    """Decode WAV / MP3 / M4A / WMA / MP4 / OGG / FLAC into float32 mono [-1..1] + metadata."""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Аудиофайл не найден: {p}")

    ext = p.suffix.lower()
    # 1. Fast pure-Python WAV path (handles 8/16/24/32-bit PCM & 32-bit IEEE Float WAV)
    if ext == ".wav":
        try:
            sr, data = wavfile.read(str(p))
            if data.ndim == 2:
                n_ch = data.shape[1]
                arr = data.astype(np.float32)
            else:
                n_ch = 1
                arr = data.astype(np.float32)
            if data.dtype == np.uint8:
                arr = (arr - 128.0) / 128.0
            elif data.dtype == np.int16:
                arr = arr / 32768.0
            elif data.dtype == np.int32:
                arr = arr / 2147483648.0
            elif data.dtype in (np.float32, np.float64):
                arr = np.clip(arr, -1.0, 1.0)
            if arr.ndim == 2:
                arr = arr.mean(axis=1)
            arr = arr.astype(np.float32)
            return {
                "samples": arr,
                "sample_rate": int(sr),
                "orig_channels": int(n_ch),
                "duration_sec": len(arr) / float(max(1, sr)),
                "decoder": "scipy_wav",
            }
        except Exception:
            pass

    # 2. Try ffmpeg if installed on PATH (handles OGG, FLAC, OPUS, WebM, MP3, etc. on Windows & Linux)
    ff = shutil.which("ffmpeg")
    if ff:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_w = Path(tf.name)
        try:
            cmd = [ff, "-y", "-i", str(p), "-ac", "1", "-ar", "44100", "-acodec", "pcm_s16le", str(tmp_w)]
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            if r.returncode == 0 and tmp_w.is_file() and tmp_w.stat().st_size > 44:
                sr, d = wavfile.read(str(tmp_w))
                arr = d.astype(np.float32) / 32768.0
                return {
                    "samples": arr,
                    "sample_rate": int(sr),
                    "orig_channels": 1,
                    "duration_sec": len(arr) / float(max(1, sr)),
                    "decoder": "ffmpeg",
                }
        finally:
            if tmp_w.exists():
                tmp_w.unlink(missing_ok=True)

    # 3. Native Windows 7 SP1–11 Media Foundation (MP3, M4A, AAC, WMA, MP4, non-standard WAV)
    if platform.system() == "Windows":
        arr, sr, n_ch = _decode_audio_via_media_foundation(p)
        return {
            "samples": arr,
            "sample_rate": int(sr),
            "orig_channels": int(n_ch),
            "duration_sec": len(arr) / float(max(1, sr)),
            "decoder": "media_foundation",
        }

    raise RuntimeError(f"Для декодирования формата '{ext}' на Linux установите ffmpeg (sudo apt install ffmpeg).")


def process_audio_to_goldsrc_wav(
    samples: np.ndarray,
    src_sr: int,
    out_wav_path: str | Path,
    target_sr: int = 22050,
    bits: int = 16,
    trim_start_sec: float = 0.0,
    trim_end_sec: float = 0.0,
    gain_db: float = 0.0,
    normalize_db: float | None = -1.5,
    fade_in_ms: int = 0,
    fade_out_ms: int = 0,
) -> dict[str, Any]:
    """Trim, normalize, fade, resample, and write a clean zero-metadata GoldSrc CS 1.6 Mono PCM WAV."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if len(arr) == 0:
        raise ValueError("Пустая аудиодорожка.")
    sr_in = max(4000, int(src_sr))
    i0 = max(0, int(round(max(0.0, float(trim_start_sec)) * sr_in)))
    i1 = len(arr) if trim_end_sec <= 0.01 else min(len(arr), int(round(float(trim_end_sec) * sr_in)))
    if i1 <= i0 + 64:
        raise ValueError("Слишком короткий отрезок обрезки (меньше 0.01 сек).")
    seg = arr[i0:i1].copy()

    # Remove DC offset cleanly
    seg -= float(np.mean(seg))

    # Peak normalization + manual gain
    if normalize_db is not None:
        peak = float(np.max(np.abs(seg)))
        if peak > 1e-5:
            target_lin = 10.0 ** (float(normalize_db) / 20.0)
            seg *= target_lin / peak
    if abs(float(gain_db)) > 0.05:
        seg *= 10.0 ** (float(gain_db) / 20.0)
    seg = np.clip(seg, -0.995, 0.995)

    # High-quality polyphase resampling to strict GoldSrc sample rate (22050 / 11025 Hz)
    sr_out = 11025 if int(target_sr) <= 16000 else 22050
    if sr_in != sr_out:
        g = math.gcd(sr_in, sr_out)
        up = sr_out // g
        down = sr_in // g
        if up <= 1000 and down <= 1000:
            seg = signal.resample_poly(seg, up, down).astype(np.float32)
        else:
            n_new = max(16, int(round(len(seg) * (sr_out / float(sr_in)))))
            seg = signal.resample(seg, n_new).astype(np.float32)

    # Smooth Fade-In / Fade-Out
    fi_n = min(len(seg) // 2, int(round(max(0, int(fade_in_ms)) * sr_out / 1000.0)))
    if fi_n > 1:
        seg[:fi_n] *= np.linspace(0.0, 1.0, fi_n, dtype=np.float32)
    fo_n = min(len(seg) // 2, int(round(max(0, int(fade_out_ms)) * sr_out / 1000.0)))
    if fo_n > 1:
        seg[-fo_n:] *= np.linspace(1.0, 0.0, fo_n, dtype=np.float32)

    seg = np.clip(seg, -1.0, 1.0)
    out_bits = 8 if int(bits) == 8 else 16
    if out_bits == 8:
        pcm_bytes = np.clip(np.round((seg * 127.0) + 128.0), 0, 255).astype(np.uint8).tobytes()
        samp_w = 1
    else:
        pcm_bytes = np.clip(np.round(seg * 32767.0), -32768, 32767).astype("<i2").tobytes()
        samp_w = 2

    # Build strict minimal RIFF WAVE PCM file (zero LIST/INFO/ID3 chunks that confuse HL1!)
    byte_rate = sr_out * 1 * samp_w
    block_align = 1 * samp_w
    data_sz = len(pcm_bytes)
    riff_sz = 36 + data_sz
    hdr = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", riff_sz, b"WAVE",
        b"fmt ", 16, 1, 1, sr_out, byte_rate, block_align, out_bits,
        b"data", data_sz,
    )
    out_p = Path(out_wav_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(out_p, hdr + pcm_bytes, create_backup=False)

    audit = inspect_goldsrc_wav(out_p)
    return {
        "ok": audit["ok"],
        "wav_path": str(out_p),
        "wav_size": out_p.stat().st_size,
        "sample_rate": sr_out,
        "bits": out_bits,
        "channels": 1,
        "duration_sec": round(len(seg) / float(sr_out), 2),
        "audit": audit,
    }


def render_waveform_image(
    samples: np.ndarray,
    duration_sec: float,
    trim_start_sec: float = 0.0,
    trim_end_sec: float = 0.0,
    width: int = 560,
    height: int = 130,
) -> Image.Image:
    """Render a crisp dark-SPARTA audio waveform with golden active trim window."""
    w, h = max(160, int(width)), max(64, int(height))
    im = Image.new("RGBA", (w, h), (16, 21, 30, 255))
    dr = ImageDraw.Draw(im)
    mid = h // 2
    dr.line([(0, mid), (w - 1, mid)], fill=(45, 58, 78, 255), width=1)

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if len(arr) < 2 or duration_sec <= 0.0:
        return im

    t_end = duration_sec if trim_end_sec <= 0.01 else min(duration_sec, float(trim_end_sec))
    t_start = max(0.0, min(t_end, float(trim_start_sec)))
    x0 = int(round((t_start / duration_sec) * (w - 1)))
    x1 = int(round((t_end / duration_sec) * (w - 1)))

    # Highlight selected trim window
    dr.rectangle([x0, 2, x1, h - 3], fill=(42, 34, 22, 180))

    # Downsample peaks per column
    step = max(1, len(arr) // w)
    for x in range(w):
        i0 = int((x / float(w)) * len(arr))
        i1 = min(len(arr), max(i0 + 1, i0 + step))
        pk = float(np.max(np.abs(arr[i0:i1])))
        bh = max(1, int(round(pk * (h * 0.44))))
        inside = (x0 <= x <= x1)
        col = (246, 196, 83, 255) if inside else (82, 102, 130, 190)
        dr.line([(x, mid - bh), (x, mid + bh)], fill=col, width=1)

    # Crisp start/end markers
    dr.line([(x0, 0), (x0, h - 1)], fill=(92, 230, 154, 255), width=2)
    dr.line([(x1, 0), (x1, h - 1)], fill=(255, 86, 86, 255), width=2)
    return im


def batch_convert_folder_to_goldsrc_wav(
    in_dir: str | Path,
    out_dir: str | Path,
    preset_key: str = "roundsound",
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Batch convert all MP3/WAV/M4A/WMA/OGG/FLAC tracks in a folder to CS 1.6 GoldSrc WAV.

    ``overrides`` replaces fields of the preset (``sample_rate``, ``bits``, ``gain_db``, fades). Source files are never overwritten.
    """
    src_d = Path(in_dir).resolve()
    dst_d = Path(out_dir).resolve()
    dst_d.mkdir(parents=True, exist_ok=True)
    cfg = {**GOLDSRC_SOUND_PRESETS.get(preset_key, GOLDSRC_SOUND_PRESETS["roundsound"]), **(overrides or {})}
    exts = {".wav", ".mp3", ".m4a", ".wma", ".aac", ".ogg", ".flac"}
    files = sorted(f for f in src_d.iterdir() if f.is_file() and f.suffix.lower() in exts)
    ok_list: list[str] = []
    err_list: list[str] = []
    taken = {f.name.lower() for f in files} if src_d == dst_d else set()
    for f in files:
        try:
            dec = decode_audio_file(f)
            t_end = min(dec["duration_sec"], float(cfg["max_sec"])) if cfg["max_sec"] > 0.1 else 0.0
            name = f"{f.stem}.wav"
            if name.lower() in taken:
                name = f"{f.stem}_{f.suffix[1:].lower()}_cs16.wav"
            taken.add(name.lower())
            out_w = dst_d / name
            process_audio_to_goldsrc_wav(
                dec["samples"], dec["sample_rate"], out_w,
                target_sr=int(cfg["sample_rate"]), bits=int(cfg["bits"]),
                trim_start_sec=0.0, trim_end_sec=t_end, gain_db=float(cfg.get("gain_db", 0.0)),
                normalize_db=cfg["normalize_db"],
                fade_in_ms=int(cfg["fade_in_ms"]), fade_out_ms=int(cfg["fade_out_ms"]),
            )
            ok_list.append(out_w.name)
        except Exception as exc:
            err_list.append(f"{f.name}: {exc}")
    return {"total": len(files), "converted": len(ok_list), "failed": len(err_list), "ok_files": ok_list, "errors": err_list, "out_dir": str(dst_d)}
