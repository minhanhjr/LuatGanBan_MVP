# -*- coding: utf-8 -*-
"""Danh mục ngôn ngữ của ứng dụng — MỘT chỗ duy nhất liệt kê các tiếng.

Giao diện chọn tiếng, danh sách nút loa và thứ tự dịch đều đọc từ đây, nên
thêm một tiếng mới chỉ cần:

  1. Thêm một dòng NgonNgu(...) vào DANH_SACH bên dưới.
  2. Thêm cấu hình dịch Việt <-> tiếng đó trong core/translate.py
     (CAU_HINH_DICH_CHUNG).
  3. Thêm giọng đọc (audio_bank / edge-tts / gTTS) trong core/tts.py
     (CAU_HINH_TTS_CHUNG).
  4. Thêm câu lệnh nhận giọng nói trong core/stt.py (_PROMPT_THEO_TIENG).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from core.config import BAT_TIENG_TAY

MA_TIENG_VIET = "viet"          # tiếng gốc: mọi câu trả lời đều soạn bằng tiếng Việt trước


def _bat_mac_dinh(bien_env: str, mac_dinh: str = "1") -> bool:
    return os.getenv(bien_env, mac_dinh) != "0"


@dataclass(frozen=True)
class NgonNgu:
    ma: str                     # mã nội bộ: 'mong', 'dao', 'tay', 'hoa', 'viet'...
    ten: str                    # tên hiện trên màn hình
    bat: bool = True            # False = tạm ẩn, không xoá code

    @property
    def nhan(self) -> str:
        return f"🔊 {self.ten}"


DANH_SACH: list[NgonNgu] = [
    NgonNgu("mong", "Tiếng Mông"),
    NgonNgu("dao", "Tiếng Dao", bat=_bat_mac_dinh("LGB_TIENG_DAO", "1")),
    NgonNgu("tay", "Tiếng Tày", bat=BAT_TIENG_TAY),
    NgonNgu("hoa", "Tiếng Hoa (Phổ thông)", bat=_bat_mac_dinh("LGB_TIENG_HOA", "1")),
    NgonNgu("quang_dong", "Tiếng Hoa (Quảng Đông)", bat=_bat_mac_dinh("LGB_TIENG_QUANG_DONG", "1")),
    NgonNgu("khmer", "Tiếng Khmer", bat=_bat_mac_dinh("LGB_TIENG_KHMER", "1")),
    NgonNgu("lao", "Tiếng Lào", bat=_bat_mac_dinh("LGB_TIENG_LAO", "1")),
    NgonNgu("thai", "Tiếng Thái", bat=_bat_mac_dinh("LGB_TIENG_THAI", "1")),
    NgonNgu("bana", "Tiếng Ba Na", bat=_bat_mac_dinh("LGB_TIENG_BANA", "0")),
    NgonNgu(MA_TIENG_VIET, "Tiếng Việt"),
]

MAC_DINH = ["mong"]             # tiếng được chọn sẵn khi mở trang


def dang_dung() -> list[NgonNgu]:
    return [n for n in DANH_SACH if n.bat]


def theo_ma(ma: str) -> NgonNgu | None:
    return next((n for n in DANH_SACH if n.ma == ma), None)
