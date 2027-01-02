# -*- coding: utf-8 -*-
"""Nhận diện giọng nói. Ưu tiên Gemini (1 API, đa ngôn ngữ, chịu nhiễu tốt),
dự phòng SpeechRecognition (Google Web Speech).
"""
from __future__ import annotations

import io

from google.genai import types

from core.llm import chon_model, danh_sach_model, get_client

PROMPT_VI = (
    "Đây là ghi âm của người dân tộc thiểu số nói tiếng Việt ở vùng cao, "
    "có thể lẫn tiếng địa phương và tiếng ồn. Hãy gõ lại CHÍNH XÁC nội dung "
    "họ nói bằng tiếng Việt có dấu. Chỉ trả về câu nói, không thêm gì khác. "
    "Nếu không nghe được, trả về đúng chữ: KHONG_RO"
)


def _tao_prompt_stt(ten_tieng: str, huong_dan_chu: str) -> str:
    return (
        f"Đây là ghi âm {ten_tieng}. {huong_dan_chu}, "
        "sau đó xuống dòng và ghi bản dịch tiếng Việt sau tiền tố 'VI: '. "
        "Nếu không nghe được, trả về đúng chữ: KHONG_RO"
    )


PROMPT_HMONG = _tao_prompt_stt("tiếng Mông (Hmong)", "Hãy gõ lại nội dung bằng chữ Mông RPA")
PROMPT_TAY = _tao_prompt_stt(
    "tiếng Tày (có thể lẫn tiếng Nùng hoặc tiếng Việt)",
    "Hãy gõ lại nội dung bằng chữ Tày–Nùng hệ Latinh",
)

_PROMPT_THEO_TIENG = {
    "mong": PROMPT_HMONG,
    "tay": PROMPT_TAY,
    "dao": _tao_prompt_stt("tiếng Dao (có thể lẫn tiếng Việt)", "Hãy tóm tắt ngắn ý hỏi bằng chữ Latinh"),
    "hoa": _tao_prompt_stt("tiếng Hoa Phổ thông", "Hãy gõ lại nội dung bằng chữ Hán giản thể"),
    "quang_dong": _tao_prompt_stt("tiếng Hoa Quảng Đông", "Hãy gõ lại nội dung bằng chữ Hán phồn thể"),
    "khmer": _tao_prompt_stt("tiếng Khmer", "Hãy gõ lại nội dung bằng chữ Khmer"),
    "lao": _tao_prompt_stt("tiếng Lào", "Hãy gõ lại nội dung bằng chữ Lào"),
    "thai": _tao_prompt_stt("tiếng Thái", "Hãy gõ lại nội dung bằng chữ Thái"),
    "bana": _tao_prompt_stt("tiếng Ba Na", "Hãy gõ lại nội dung bằng chữ Ba Na hệ Latinh"),
}


def _mime(name: str) -> str:
    n = (name or "").lower()
    if n.endswith(".mp3"):
        return "audio/mpeg"
    if n.endswith(".m4a"):
        return "audio/mp4"
    if n.endswith((".ogg", ".opus")):
        return "audio/ogg"
    return "audio/wav"


def stt_gemini(audio_bytes: bytes, *, ten_file: str = "rec.wav", tieng_mong: bool = False,
               ngon_ngu: str | None = None) -> str:
    """ngon_ngu: mã trong core.ngon_ngu ('mong', 'tay', 'hoa', 'khmer', 'viet'...)."""
    ngon_ngu = ngon_ngu or ("mong" if tieng_mong else "viet")
    part = types.Part.from_bytes(data=audio_bytes, mime_type=_mime(ten_file))
    noi_dung = [_PROMPT_THEO_TIENG.get(ngon_ngu, PROMPT_VI), part]
    ten_model = chon_model("stt")
    for lan in range(2):
        try:
            resp = get_client().models.generate_content(
                model=ten_model, contents=noi_dung,
                config=types.GenerateContentConfig(temperature=0.0),
            )
            return (resp.text or "").strip()
        except Exception as e:
            s = str(e).lower()
            if lan == 0 and ("404" in s or "not_found" in s or "no longer available" in s):
                danh_sach_model(lam_moi=True)          # model bị gỡ -> dò lại
                moi = chon_model("stt")
                if moi != ten_model:
                    ten_model = moi
                    continue
            raise
    return ""


def stt_du_phong(audio_file) -> str:
    """SpeechRecognition — chỉ dùng khi Gemini lỗi. Yêu cầu file WAV."""
    import speech_recognition as sr
    r = sr.Recognizer()
    with sr.AudioFile(audio_file) as source:
        return r.recognize_google(r.record(source), language="vi-VN")


def nghe(audio_value, *, tieng_mong: bool = False, ngon_ngu: str | None = None) -> tuple[str, str]:
    """Trả về (van_ban, nguon). audio_value = st.audio_input(...)"""
    raw = audio_value.getvalue() if hasattr(audio_value, "getvalue") else audio_value.read()
    ten = getattr(audio_value, "name", "rec.wav")
    try:
        txt = stt_gemini(raw, ten_file=ten, tieng_mong=tieng_mong, ngon_ngu=ngon_ngu)
        if txt and txt != "KHONG_RO":
            return txt, "gemini"
    except Exception:
        pass
    try:
        return stt_du_phong(io.BytesIO(raw)), "google_web_speech"
    except Exception:
        return "", "that_bai"
