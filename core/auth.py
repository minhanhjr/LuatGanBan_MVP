# -*- coding: utf-8 -*-
"""Quản lý tài khoản & phân quyền.

Lưu trong vùng bền vững `data/cache/ben_vung/users.json` (gắn volume Docker)
để không bị mất khi dựng lại container. Mật khẩu KHÔNG lưu dạng chữ thường:
băm bằng PBKDF2-HMAC-SHA256 (200.000 vòng, mỗi tài khoản một muối riêng).
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile
import threading
import time
from datetime import datetime

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

from core.config import BEN_VUNG, DATA, di_chuyen_tu_ban_cu

_DEFAULT_USERS_FILE = BEN_VUNG / "users.json"
_LEGACY_USERS_FILE = DATA / "users.json"
USERS_FILE = _DEFAULT_USERS_FILE
VONG_LAP = 200_000

# Giới hạn số lần đăng nhập sai liên tiếp (chống dò mật khẩu & quá tải CPU PBKDF2)
MAX_SAI_LIEN_TIEP = 5
CUA_SO_SAI_S = 300
THOI_GIAN_KHOA_S = 300
_MAX_THEO_DOI_USER = 500
_DUMMY_MUOI = "00" * 16

_USER_IO_LOCK = threading.Lock()
_AUTH_RL_LOCK = threading.Lock()
_lich_su_sai: dict[str, list[float]] = {}
_khoa_den: dict[str, float] = {}

# ------------------------------------------------------------------ Vai trò
VAI_TRO = {
    "admin":      "Quản trị viên (Admin)",
    "can_bo":     "Cán bộ",
    "giang_vien": "Giảng viên",
    "ctv":        "CTV ngôn ngữ",
}


def nhan_vai_tro(vai_tro: str) -> str:
    return VAI_TRO.get(vai_tro, vai_tro or "Cán bộ")


# ------------------------------------------------------------------ Quyền
QUYEN = {
    "kho_thu_tuc":      "Kho thủ tục — xem, sửa danh mục, làm nóng câu trả lời",
    "cap_nhat_du_lieu": "Cập nhật dữ liệu — upload Excel/PDF, bóc tách lại",
    "cau_tra_loi":      "Kiểm duyệt câu trả lời — xem trạng thái (Admin mới được ký duyệt)",
    "tu_vung_giong":    "Từ vựng & giọng đọc — từ điển Việt–Mông, ngân hàng giọng",
    "bo_nho_tam":       "Bộ nhớ tạm — xem và xoá cache",
}
QUYEN_ADMIN = "tai_khoan"          # riêng admin: quản lý tài khoản
TAT_CA_QUYEN = list(QUYEN.keys())

# Tài khoản khởi tạo lần đầu (mật khẩu sẽ được băm ngay, file gốc không lưu chữ thường)
MAC_DINH = [
    ("admin_Minh", "admin",        "admin",      "Minh — quản trị hệ thống"),
    ("APAG_han",   "123123",       "ctv",        "CTV ngôn ngữ Hân"),
    ("APAG_thai",  "123123",       "ctv",        "CTV ngôn ngữ Thái"),
    ("APAG_gv",    "giangvien123", "giang_vien", "Giảng viên hướng dẫn"),
]


# ------------------------------------------------------------------ Khóa I/O
@contextmanager
def _khoa_tep_users(duong_dan: Path):
    """Khóa luồng và khóa tệp liên tiến trình khi đọc/ghi users.json."""
    with _USER_IO_LOCK:
        duong_dan.parent.mkdir(parents=True, exist_ok=True)
        if fcntl is None:
            yield
            return
        lock_path = duong_dan.with_suffix(".lock")
        with lock_path.open("a+", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _dam_bao_di_chuyen_ban_cu() -> None:
    if USERS_FILE == _DEFAULT_USERS_FILE:
        di_chuyen_tu_ban_cu(USERS_FILE, _LEGACY_USERS_FILE)


# ------------------------------------------------------------------ Giới hạn thử sai
def _khoa_ten(ten: str) -> str:
    return (ten or "").strip().lower()


def kiem_tra_khoa_dang_nhap(ten: str) -> int:
    """Trả về số giây còn bị tạm khóa đăng nhập (0 nếu không bị khóa)."""
    k = _khoa_ten(ten)
    if not k:
        return 0
    now = time.monotonic()
    with _AUTH_RL_LOCK:
        den = _khoa_den.get(k, 0.0)
        if den > now:
            return int(math.ceil(den - now))
        if k in _khoa_den:
            _khoa_den.pop(k, None)
    return 0


def _ghi_nhan_dang_nhap_sai(ten: str) -> int:
    """Ghi nhận 1 lần đăng nhập sai; trả về số giây khóa nếu chạm ngưỡng."""
    k = _khoa_ten(ten)
    if not k:
        return 0
    now = time.monotonic()
    with _AUTH_RL_LOCK:
        if len(_lich_su_sai) >= _MAX_THEO_DOI_USER and k not in _lich_su_sai:
            # Dọn các mục hết hạn trước để tránh phình bộ nhớ
            for old_k in list(_lich_su_sai.keys()):
                _lich_su_sai[old_k] = [t for t in _lich_su_sai[old_k] if now - t < CUA_SO_SAI_S]
                if not _lich_su_sai[old_k]:
                    _lich_su_sai.pop(old_k, None)
            if len(_lich_su_sai) >= _MAX_THEO_DOI_USER:
                _lich_su_sai.pop(next(iter(_lich_su_sai)), None)
        if len(_khoa_den) >= _MAX_THEO_DOI_USER:
            for old_k in list(_khoa_den.keys()):
                if _khoa_den[old_k] <= now:
                    _khoa_den.pop(old_k, None)

        ds = [t for t in _lich_su_sai.get(k, []) if now - t < CUA_SO_SAI_S]
        ds.append(now)
        if len(ds) >= MAX_SAI_LIEN_TIEP:
            _khoa_den[k] = now + THOI_GIAN_KHOA_S
            _lich_su_sai.pop(k, None)
            return THOI_GIAN_KHOA_S
        _lich_su_sai[k] = ds
    return 0


def xoa_khoa_dang_nhap(ten: str | None = None) -> None:
    with _AUTH_RL_LOCK:
        if ten is None:
            _lich_su_sai.clear()
            _khoa_den.clear()
        else:
            k = _khoa_ten(ten)
            _lich_su_sai.pop(k, None)
            _khoa_den.pop(k, None)


# ------------------------------------------------------------------ Băm
def bam(mat_khau: str, muoi: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", mat_khau.encode("utf-8"),
                               bytes.fromhex(muoi), VONG_LAP).hex()


def _tao_ban_ghi(ten: str, mat_khau: str, vai_tro: str, mo_ta: str,
                 quyen: list[str] | None = None) -> dict:
    muoi = secrets.token_hex(16)
    vt = vai_tro if vai_tro in VAI_TRO else "can_bo"
    return {
        "ten_dang_nhap": ten,
        "mo_ta": mo_ta,
        "vai_tro": vt,
        "quyen": TAT_CA_QUYEN if quyen is None else quyen,
        "muoi": muoi,
        "bam": bam(mat_khau, muoi),
        "kich_hoat": True,
        "tao_luc": datetime.now().isoformat(timespec="seconds"),
        "dang_nhap_cuoi": "",
        "phai_doi_mk": False,
    }


# ------------------------------------------------------------------ Đọc/ghi
def _luu_users_da_khoa(users: dict[str, dict]) -> None:
    USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tep_tam: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=USERS_FILE.parent,
                                prefix=".users_", suffix=".tmp", delete=False) as tf:
            tep_tam = Path(tf.name)
            json.dump(users, tf, ensure_ascii=False, indent=2)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tep_tam, USERS_FILE)
        tep_tam = None
    finally:
        if tep_tam is not None:
            tep_tam.unlink(missing_ok=True)


def doc_users() -> dict[str, dict]:
    _dam_bao_di_chuyen_ban_cu()
    if not USERS_FILE.exists():
        khoi_tao_mac_dinh()
    try:
        return json.loads(USERS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def luu_users(users: dict[str, dict]) -> None:
    with _khoa_tep_users(USERS_FILE):
        _luu_users_da_khoa(users)


def khoi_tao_mac_dinh(ghi_de: bool = False) -> dict[str, dict]:
    _dam_bao_di_chuyen_ban_cu()
    with _khoa_tep_users(USERS_FILE):
        if USERS_FILE.exists() and not ghi_de:
            try:
                return json.loads(USERS_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        users = {t: _tao_ban_ghi(t, mk, vt, mt) for t, mk, vt, mt in MAC_DINH}
        _luu_users_da_khoa(users)
    if ghi_de:
        xoa_khoa_dang_nhap(None)
    return users


# ------------------------------------------------------------------ Nghiệp vụ
def kiem_tra_dang_nhap(ten: str, mat_khau: str) -> dict | None:
    ten_sach = (ten or "").strip()
    if not ten_sach:
        return None
    if kiem_tra_khoa_dang_nhap(ten_sach) > 0:
        return None

    users = doc_users()
    u = users.get(ten_sach)
    if not u or not u.get("kich_hoat", True):
        # Thực hiện băm giả để giữ thời gian phản hồi đồng nhất, tránh dò tên tài khoản
        bam(mat_khau or "", _DUMMY_MUOI)
        _ghi_nhan_dang_nhap_sai(ten_sach)
        return None

    if not secrets.compare_digest(bam(mat_khau or "", u["muoi"]), u["bam"]):
        _ghi_nhan_dang_nhap_sai(ten_sach)
        return None

    xoa_khoa_dang_nhap(ten_sach)
    with _khoa_tep_users(USERS_FILE):
        try:
            fresh_users = json.loads(USERS_FILE.read_text(encoding="utf-8"))
        except Exception:
            fresh_users = users
        u_moi = fresh_users.get(u["ten_dang_nhap"])
        if not u_moi or not u_moi.get("kich_hoat", True):
            return None
        u_moi["dang_nhap_cuoi"] = datetime.now().isoformat(timespec="seconds")
        fresh_users[u_moi["ten_dang_nhap"]] = u_moi
        _luu_users_da_khoa(fresh_users)
        return u_moi


def tao_user(ten: str, mat_khau: str, vai_tro: str = "can_bo",
             mo_ta: str = "", quyen: list[str] | None = None) -> tuple[bool, str]:
    ten = (ten or "").strip()
    if not ten:
        return False, "Tên đăng nhập không được để trống."
    if len(mat_khau or "") < 4:
        return False, "Mật khẩu phải từ 4 ký tự trở lên."
    with _khoa_tep_users(USERS_FILE):
        users = doc_users() if USERS_FILE.exists() else {}
        if ten in users:
            return False, f"Tên đăng nhập '{ten}' đã tồn tại."
        users[ten] = _tao_ban_ghi(ten, mat_khau, vai_tro, mo_ta, quyen)
        _luu_users_da_khoa(users)
    return True, f"Đã tạo tài khoản '{ten}'."


def doi_mat_khau(ten: str, mat_khau_moi: str) -> tuple[bool, str]:
    if len(mat_khau_moi or "") < 4:
        return False, "Mật khẩu phải từ 4 ký tự trở lên."
    with _khoa_tep_users(USERS_FILE):
        users = doc_users() if USERS_FILE.exists() else {}
        if ten not in users:
            return False, "Không tìm thấy tài khoản."
        muoi = secrets.token_hex(16)
        users[ten].update({"muoi": muoi, "bam": bam(mat_khau_moi, muoi), "phai_doi_mk": False})
        _luu_users_da_khoa(users)
    xoa_khoa_dang_nhap(ten)
    return True, f"Đã đổi mật khẩu cho '{ten}'."


def cap_nhat_quyen(ten: str, quyen: list[str], vai_tro: str | None = None,
                   mo_ta: str | None = None, kich_hoat: bool | None = None) -> tuple[bool, str]:
    with _khoa_tep_users(USERS_FILE):
        users = doc_users() if USERS_FILE.exists() else {}
        if ten not in users:
            return False, "Không tìm thấy tài khoản."
        users[ten]["quyen"] = [q for q in quyen if q in QUYEN]
        if vai_tro is not None and vai_tro in VAI_TRO:
            users[ten]["vai_tro"] = vai_tro
        if mo_ta is not None:
            users[ten]["mo_ta"] = mo_ta
        if kich_hoat is not None:
            users[ten]["kich_hoat"] = bool(kich_hoat)
        if _dem_admin(users) == 0:
            return False, "Phải còn ít nhất một tài khoản quản trị đang hoạt động."
        _luu_users_da_khoa(users)
    return True, f"Đã cập nhật '{ten}'."


def xoa_user(ten: str) -> tuple[bool, str]:
    with _khoa_tep_users(USERS_FILE):
        users = doc_users() if USERS_FILE.exists() else {}
        if ten not in users:
            return False, "Không tìm thấy tài khoản."
        con_lai = {k: v for k, v in users.items() if k != ten}
        if _dem_admin(con_lai) == 0:
            return False, "Không thể xoá tài khoản quản trị cuối cùng."
        _luu_users_da_khoa(con_lai)
    xoa_khoa_dang_nhap(ten)
    return True, f"Đã xoá '{ten}'."


def _dem_admin(users: dict[str, dict]) -> int:
    return sum(1 for u in users.values()
               if u.get("vai_tro") == "admin" and u.get("kich_hoat", True))


# ------------------------------------------------------------ Dùng trong app (SEC-03)
def _dong_bo_phien(session_state) -> dict | None:
    """Đọc lại bản ghi tài khoản mới nhất từ ổ đĩa để thu hồi quyền/khoá có hiệu lực ngay."""
    u_cu = session_state.get("nguoi_dung")
    if not u_cu:
        return None
    ten = u_cu.get("ten_dang_nhap")
    if not ten:
        session_state.pop("nguoi_dung", None)
        return None
    fresh = doc_users().get(ten)
    if not fresh or not fresh.get("kich_hoat", True):
        session_state.pop("nguoi_dung", None)
        return None
    session_state["nguoi_dung"] = fresh
    return fresh


def nguoi_dang_nhap():
    import streamlit as st
    return _dong_bo_phien(st.session_state)


def la_admin() -> bool:
    u = nguoi_dang_nhap()
    return bool(u and u.get("vai_tro") == "admin")


def co_quyen(quyen: str) -> bool:
    u = nguoi_dang_nhap()
    if not u:
        return False
    if u.get("vai_tro") == "admin":
        return True                       # admin có mọi quyền
    return quyen in (u.get("quyen") or [])


def quyen_cua(u: dict) -> list[str]:
    return TAT_CA_QUYEN if u.get("vai_tro") == "admin" else (u.get("quyen") or [])


def chan_neu_thieu_quyen(quyen: str) -> bool:
    """Trả True nếu ĐƯỢC phép; nếu không thì vẽ thông báo và trả False."""
    import streamlit as st
    if co_quyen(quyen):
        return True
    st.error(f"Tài khoản của bạn không có quyền: **{QUYEN.get(quyen, quyen)}**. "
             "Liên hệ quản trị viên để được cấp.")
    return False
