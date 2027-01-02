# -*- coding: utf-8 -*-
"""NHIỆM VỤ 1b — Phát giọng nói đa ngôn ngữ & tiếng Mông.

Ưu tiên độ tự nhiên và giọng người thật:
  1. audio_bank   – file thu sẵn của người bản địa (.m4a/.mp3/.wav/.ogg/.opus) hoặc file
                    sinh sẵn từ Meta MMS (0 đồng, 0 tốn RAM VPS).
  2. edge_neural  – Microsoft Edge Neural TTS (giọng trầm bổng tự nhiên như
                    người nói thật cho Việt, Hoa, Quảng Đông, Khmer, Lào, Thái).
  3. local_neural – model neural chạy cục bộ (tiếng Mông).
  4. vi_phonetic / gtts_fallback – dự phòng nhẹ khi mất kết nối tới Edge TTS.
  5. off          – chỉ phát tiếng Việt + hiện chữ.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import subprocess
from pathlib import Path

from core.config import AUDIO_BANK, CACHE_AUDIO, TTS_HMONG_PROVIDER
from core.hmong.rpa_vi import co_ve_la_rpa, rpa_sang_vi

BANK_INDEX = AUDIO_BANK / "index.json"

# Cấu hình giọng neural trầm bổng tự nhiên (Edge TTS) + gTTS dự phòng
CAU_HINH_TTS_CHUNG: dict[str, dict[str, str | None]] = {
    "viet": {"voice": "vi-VN-HoaiMyNeural", "rate": "-4%", "pitch": "+0Hz", "gtts": "vi"},
    "hoa": {"voice": "zh-CN-XiaoxiaoNeural", "rate": "-4%", "pitch": "+0Hz", "gtts": "zh-CN"},
    "quang_dong": {"voice": "zh-HK-HiuMaanNeural", "rate": "-4%", "pitch": "+0Hz", "gtts": "yue"},
    "khmer": {"voice": "km-KH-SreymomNeural", "rate": "-5%", "pitch": "+0Hz", "gtts": "km"},
    "lao": {"voice": "lo-LA-KeomanyNeural", "rate": "-5%", "pitch": "+0Hz", "gtts": None},
    "thai": {"voice": "th-TH-PremwadeeNeural", "rate": "-5%", "pitch": "+0Hz", "gtts": "th"},
}


# ------------------------------------------------------------------ tiện ích
def _hash(text: str, tag: str) -> str:
    return hashlib.sha256(f"{tag}::{text}".encode("utf-8")).hexdigest()[:24]


def _chuan_hoa(text: str) -> str:
    return " ".join((text or "").lower().split())


def _chay_async(coro) -> None:
    """Chạy coroutine an toàn dù đang ở trong hay ngoài event loop của Streamlit."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro)
        return
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, coro).result()


# ---------------------------------------------------------- 1. AUDIO BANK
def _load_bank() -> dict:
    if BANK_INDEX.exists():
        try:
            return json.loads(BANK_INDEX.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def tts_audio_bank(text: str, *, key: str | None = None,
                   ma_ngon_ngu: str = "mong") -> Path | None:
    """Tìm file thu sẵn trong audio_bank cho tiếng Mông hoặc bất kỳ ngôn ngữ nào."""
    bank = _load_bank()
    if key:
        # 1) Tra theo khóa riêng từng ngôn ngữ (vd. theo_thu_tuc_dao, theo_thu_tuc_bana)
        if ma_ngon_ngu != "mong":
            f_rieng = (bank.get(f"theo_thu_tuc_{ma_ngon_ngu}") or {}).get(key)
            if f_rieng and (AUDIO_BANK / f_rieng).exists():
                return AUDIO_BANK / f_rieng
            for ext in (".m4a", ".mp3", ".wav", ".ogg", ".opus"):
                cand = AUDIO_BANK / "thu_tuc" / ma_ngon_ngu / f"{key}{ext}"
                if cand.exists():
                    return cand

        # 2) Tương thích ngược với khóa chung cũ và thư mục thu âm của tiếng Mông
        if ma_ngon_ngu == "mong":
            f = (bank.get("theo_thu_tuc") or bank.get("theo_thu_tuc_mong") or {}).get(key)
            if f and (AUDIO_BANK / f).exists():
                return AUDIO_BANK / f
            for ext in (".m4a", ".mp3", ".wav", ".ogg", ".opus"):
                cand = AUDIO_BANK / "thu_tuc" / "mong" / f"{key}{ext}"
                if cand.exists():
                    return cand

    if ma_ngon_ngu == "mong" and text:
        f = (bank.get("theo_cau") or {}).get(_chuan_hoa(text))
        if f and (AUDIO_BANK / f).exists():
            return AUDIO_BANK / f

    return None


def _nguon_audio_bank(ma_ngon_ngu: str) -> str:
    bank = _load_bank()
    nguon = (bank.get("nguon_audio") or {}).get(ma_ngon_ngu, "")
    return "audio_bank_mms" if nguon == "mms" else "audio_bank"


# ------------------------------------------------------- 2. LOCAL NEURAL TTS
LOCAL_TTS_SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "tts_hmong_local.py"


def tts_local_neural(text_rpa: str) -> Path | None:
    if not LOCAL_TTS_SCRIPT.exists():
        return None
    out = CACHE_AUDIO / f"neural_{_hash(text_rpa, 'neural')}.wav"
    if out.exists():
        return out
    try:
        r = subprocess.run(
            ["python", str(LOCAL_TTS_SCRIPT), "--text", text_rpa, "--out", str(out)],
            capture_output=True, text=True, timeout=120,
        )
        if r.returncode == 0 and out.exists() and out.stat().st_size > 1024:
            return out
    except Exception:
        pass
    return None


# ------------------------------------------------- 3. EDGE NEURAL & GTTS
def _tts_edge_neural(
    text: str,
    *,
    voice: str,
    tag: str,
    rate: str = "-4%",
    pitch: str = "+0Hz",
) -> Path | None:
    """Tổng hợp giọng đọc neural tự nhiên có trầm bổng (Edge TTS)."""
    if not (text or "").strip():
        return None
    CACHE_AUDIO.mkdir(parents=True, exist_ok=True)
    out = CACHE_AUDIO / f"edge_{tag}_{_hash(f'{voice}|{rate}|{pitch}|{text}', tag)}.mp3"
    if out.exists() and out.stat().st_size > 256:
        return out
    try:
        import edge_tts

        async def _run() -> None:
            await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(out))

        _chay_async(_run())
        return out if out.exists() and out.stat().st_size > 256 else None
    except Exception:
        out.unlink(missing_ok=True)
        return None


def _tts_gtts(text: str, *, lang: str, tag: str) -> Path | None:
    if not (text or "").strip():
        return None
    CACHE_AUDIO.mkdir(parents=True, exist_ok=True)
    out = CACHE_AUDIO / f"gtts_{tag}_{_hash(f'{lang}|{text}', tag)}.mp3"
    if out.exists() and out.stat().st_size > 256:
        return out
    try:
        from gtts import gTTS
        gTTS(text=text, lang=lang, slow=False).save(str(out))
        return out if out.exists() and out.stat().st_size > 256 else None
    except Exception:
        out.unlink(missing_ok=True)
        return None


def tts_tieng_viet(text: str, *, tag: str = "vi") -> Path | None:
    """TTS tiếng Việt: ưu tiên giọng Neural trầm bổng tự nhiên (Edge TTS), dự phòng gTTS."""
    if not (text or "").strip():
        return None
    # Các tag phiên âm tiếng dân tộc (hmong_phonetic, tay) giữ gTTS theo chính tả tiếng Việt
    if tag in ("hmong_phonetic", "tay"):
        return _tts_gtts(text, lang="vi", tag=tag)

    cfg = CAU_HINH_TTS_CHUNG["viet"]
    p = _tts_edge_neural(
        text,
        voice=str(cfg["voice"]),
        tag=f"{tag}_neural",
        rate=str(cfg["rate"]),
        pitch=str(cfg["pitch"]),
    )
    if p is not None:
        return p
    return _tts_gtts(text, lang="vi", tag=tag)


def tts_vi_phonetic(text_rpa: str) -> Path | None:
    """Phiên âm sang chính tả kiểu Việt rồi đọc bằng giọng Việt."""
    text_vn = rpa_sang_vi(text_rpa) if co_ve_la_rpa(text_rpa) else text_rpa
    return tts_tieng_viet(text_vn, tag="hmong_phonetic")


# ------------------------------------------------------------ điều phối
def phat_tieng_mong(
    text_rpa: str,
    *,
    key: str | None = None,
    provider: str | None = None,
) -> tuple[Path | None, str]:
    """Trả về (đường dẫn file âm thanh | None, tên tầng đã dùng)."""
    provider = provider or TTS_HMONG_PROVIDER
    if provider == "off" or not (text_rpa or "").strip():
        return None, "off"

    thu_tu = {
        "auto": ["audio_bank", "local_neural", "vi_phonetic"],
        "audio_bank": ["audio_bank"],
        "local_neural": ["local_neural"],
        "cosyvoice": ["local_neural"],
        "vi_phonetic": ["vi_phonetic"],
    }.get(provider, ["vi_phonetic"])

    for tang in thu_tu:
        if tang == "audio_bank":
            p = tts_audio_bank(text_rpa, key=key, ma_ngon_ngu="mong")
        elif tang == "local_neural":
            p = tts_local_neural(text_rpa)
        else:
            p = tts_vi_phonetic(text_rpa)
        if p is not None:
            return p, tang
    return None, "that_bai"


def phat_tieng_tay(text_tay: str, *, key: str | None = None) -> tuple[Path | None, str]:
    """Tiếng Tày: ưu tiên file thu sẵn nếu có, dự phòng giọng Việt đọc chữ Tày–Nùng."""
    p_bank = tts_audio_bank(text_tay, key=key, ma_ngon_ngu="tay")
    if p_bank is not None:
        return p_bank, _nguon_audio_bank("tay")
    if not (text_tay or "").strip():
        return None, "off"
    p = tts_tieng_viet(text_tay, tag="tay")
    return (p, "vi_doc_tay") if p else (None, "that_bai")


def phat_ngon_ngu(
    text: str,
    *,
    ma_ngon_ngu: str,
    key: str | None = None,
) -> tuple[Path | None, str]:
    """Hàm thống nhất phát âm thanh cho các ngôn ngữ mới:
    audio_bank (người thật / MMS) -> edge_neural (trầm bổng tự nhiên) -> gtts_fallback.
    """
    if ma_ngon_ngu == "mong":
        return phat_tieng_mong(text, key=key)
    if ma_ngon_ngu == "tay":
        return phat_tieng_tay(text, key=key)

    # 1. Ưu tiên tuyệt đối kho thu âm sẵn / Meta MMS đã pre-render
    p_bank = tts_audio_bank(text, key=key, ma_ngon_ngu=ma_ngon_ngu)
    if p_bank is not None:
        return p_bank, _nguon_audio_bank(ma_ngon_ngu)

    cfg = CAU_HINH_TTS_CHUNG.get(ma_ngon_ngu)
    if not cfg or not (text or "").strip():
        return None, "chua_co_audio"

    # 2. Giọng neural tự nhiên có trầm bổng (Edge TTS)
    if cfg.get("voice"):
        p_edge = _tts_edge_neural(
            text,
            voice=str(cfg["voice"]),
            tag=ma_ngon_ngu,
            rate=str(cfg.get("rate") or "-4%"),
            pitch=str(cfg.get("pitch") or "+0Hz"),
        )
        if p_edge is not None:
            return p_edge, "edge_neural"

    # 3. Dự phòng gTTS nếu Edge TTS tạm lỗi
    if cfg.get("gtts"):
        p_gtts = _tts_gtts(text, lang=str(cfg["gtts"]), tag=ma_ngon_ngu)
        if p_gtts is not None:
            return p_gtts, "gtts_fallback"

    return None, "that_bai"


NHAN_TANG = {
    "vi_doc_tay": "🔤 Giọng máy tiếng Việt đọc chữ Tày (bản thử)",
    "audio_bank": "🎙️ Giọng người bản địa thu sẵn",
    "audio_bank_mms": "🗣️ Giọng đọc cộng đồng (Meta MMS, bản thử nghiệm)",
    "edge_neural": "🗣️ Giọng đọc tự nhiên (Neural, bản thử nghiệm)",
    "gtts_fallback": "🔤 Giọng máy dự phòng (tạm thời)",
    "local_neural": "🤖 Giọng máy (model tiếng Mông)",
    "vi_phonetic": "🔤 Giọng máy đọc phiên âm (tạm thời, chưa chuẩn)",
    "chua_co_audio": "🔇 Thủ tục này chưa có file giọng đọc",
    "off": "🔇 Đã tắt giọng đọc",
    "that_bai": "⚠️ Chưa tạo được giọng nói",
}
