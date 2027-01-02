# -*- coding: utf-8 -*-
"""Lớp bọc Gemini: tự dò model khả dụng, tự chuyển đổi key Credit <-> Free và cache đĩa.

Ba tình huống vận hành thực tế được xử lý tự động tại đây:
  1. Hết credit trả phí (402 / prepayment credits depleted / billing):
     Khi ở chế độ 'auto', hệ thống tự chuyển ngay sang key miễn phí dự phòng
     (`GEMINI_API_KEY_FREE`) trên chính yêu cầu đang chạy, rồi định kỳ thử lại
     key chính (`GEMINI_API_KEY`). Khi bạn nạp thêm credit, hệ thống tự động
     quay lại dùng key chính theo chế độ Auto giữa 2 key.
  2. 404 NOT_FOUND / 429 với "limit: 0":
     Ghi model đó vào sổ đen của riêng key đang dùng (nhớ 24 giờ), chuyển ngay
     sang model kế tiếp trong danh sách ưu tiên.
  3. 429 thường (hết lượt mỗi phút):
     Đổi sang model khác cùng key trước -> hết model thì chuyển key dự phòng (nếu có)
     -> hết cách mới chờ theo `retryDelay`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from google import genai
from google.genai import types

from core.config import (BEN_VUNG, CACHE_MODELS, CACHE_SIMPLIFIED,
                         LOAI_TRU_MODEL, MODEL_FAST, MODEL_QUALITY, MODEL_STT,
                         UU_TIEN_FAST, UU_TIEN_QUALITY, UU_TIEN_STT)

_LOCK = threading.RLock()
_clients: dict[str, tuple[str, genai.Client]] = {}
_da_chon_tier: dict[str, dict[str, str]] = {"paid": {}, "free": {}}
_danh_sach_tier: dict[str, list[str] | None] = {"paid": None, "free": None}
_so_den_tier: dict[str, dict[str, float] | None] = {"paid": None, "free": None}

LLM_MODE_FILE = BEN_VUNG / "llm_mode.json"
CHE_DO_HOP_LE = ("auto", "paid", "free")
THOI_HAN_SO_DEN = 24 * 3600                      # thử lại model bị chặn sau 1 ngày
THOI_HAN_KIEM_TRA_CREDIT = float(os.getenv("LGB_CREDIT_RETRY_SEC", "600"))
CHO_TOI_DA = 25                                  # không bao giờ bắt người dùng chờ quá 25s


# =============================================== QUẢN LÝ KEY & CHẾ ĐỘ AUTO
def _doc_env_hoac_secret(ten: str) -> str:
    val = (os.getenv(ten) or "").strip()
    if val:
        return val
    try:
        import streamlit as st
        if hasattr(st, "secrets") and ten in st.secrets:
            return str(st.secrets[ten] or "").strip()
    except Exception:
        pass
    return ""


def _key_cho_tier(tier: str) -> str:
    if tier == "free":
        k_free = _doc_env_hoac_secret("GEMINI_API_KEY_FREE")
        k_paid = _doc_env_hoac_secret("GEMINI_API_KEY")
        # Tránh lặp lại đúng cùng 1 API key nếu vô tình đặt trùng
        if k_free and k_free != k_paid:
            return k_free
        return k_free if not k_paid else ""
    return _doc_env_hoac_secret("GEMINI_API_KEY")


def _cac_tier_kha_dung() -> list[str]:
    return [t for t in ("paid", "free") if _key_cho_tier(t)]


def _che_do_mac_dinh() -> str:
    m = (os.getenv("LGB_GEMINI_MODE") or "auto").strip().lower()
    return m if m in CHE_DO_HOP_LE else "auto"


def _doc_trang_thai_file() -> dict[str, Any]:
    mac_dinh: dict[str, Any] = {
        "che_do": _che_do_mac_dinh(),
        "paid_het_credit_luc": 0.0,
        "ly_do_paid": "",
        "dang_dung": "paid" if _key_cho_tier("paid") else ("free" if _key_cho_tier("free") else "paid"),
    }
    if LLM_MODE_FILE.exists():
        try:
            d = json.loads(LLM_MODE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                if d.get("che_do") in CHE_DO_HOP_LE:
                    mac_dinh["che_do"] = d["che_do"]
                if isinstance(d.get("paid_het_credit_luc"), (int, float)):
                    mac_dinh["paid_het_credit_luc"] = float(d["paid_het_credit_luc"])
                if isinstance(d.get("ly_do_paid"), str):
                    mac_dinh["ly_do_paid"] = d["ly_do_paid"]
                if d.get("dang_dung") in ("paid", "free"):
                    mac_dinh["dang_dung"] = d["dang_dung"]
        except Exception:
            pass
    return mac_dinh


def _luu_trang_thai_file(state: dict[str, Any]) -> None:
    _ghi_json_an_toan(LLM_MODE_FILE, state, indent=1)


def _danh_dau_paid_het_credit(ly_do: str = "") -> None:
    with _LOCK:
        st = _doc_trang_thai_file()
        st["paid_het_credit_luc"] = time.time()
        st["ly_do_paid"] = (ly_do or "Hết credit / quota")[:200]
        if _key_cho_tier("free"):
            st["dang_dung"] = "free"
        _luu_trang_thai_file(st)


def _danh_dau_tier_thanh_cong(tier: str) -> None:
    with _LOCK:
        st = _doc_trang_thai_file()
        thay_doi = False
        if tier == "paid":
            if st.get("paid_het_credit_luc", 0.0) > 0 or st.get("ly_do_paid"):
                st["paid_het_credit_luc"] = 0.0
                st["ly_do_paid"] = ""
                thay_doi = True
            if st.get("dang_dung") != "paid":
                st["dang_dung"] = "paid"
                thay_doi = True
        elif tier == "free" and st.get("dang_dung") != "free":
            st["dang_dung"] = "free"
            thay_doi = True
        if thay_doi:
            _luu_trang_thai_file(st)


def dat_che_do_llm(che_do: str) -> str:
    """Đặt chế độ sử dụng Gemini API: 'auto' | 'paid' | 'free'."""
    che_do_chuan = (che_do or "auto").strip().lower()
    if che_do_chuan not in CHE_DO_HOP_LE:
        raise ValueError(f"Chế độ không hợp lệ: {che_do}")
    with _LOCK:
        st = _doc_trang_thai_file()
        st["che_do"] = che_do_chuan
        if che_do_chuan in ("auto", "paid"):
            st["paid_het_credit_luc"] = 0.0
            st["ly_do_paid"] = ""
            if _key_cho_tier("paid"):
                st["dang_dung"] = "paid"
        elif che_do_chuan == "free" and _key_cho_tier("free"):
            st["dang_dung"] = "free"
        _luu_trang_thai_file(st)
    return che_do_chuan


def _thu_tu_tier() -> tuple[list[str], bool]:
    """Trả về (danh_sach_tier_uu_tien, dang_thu_khoi_phuc_paid)."""
    with _LOCK:
        st = _doc_trang_thai_file()
        che_do = st["che_do"]
        het_luc = float(st.get("paid_het_credit_luc", 0.0))

    has_paid = bool(_key_cho_tier("paid"))
    has_free = bool(_key_cho_tier("free"))

    if not has_paid and not has_free:
        return ["paid"], False

    if che_do == "free":
        if has_free:
            return ["free"], False
        raise RuntimeError(
            "Chế độ Gemini đang đặt là 'free' nhưng chưa cấu hình GEMINI_API_KEY_FREE."
        )

    if che_do == "paid":
        if has_paid:
            return ["paid"], False
        raise RuntimeError(
            "Chế độ Gemini đang đặt là 'paid' nhưng chưa cấu hình GEMINI_API_KEY."
        )

    # Chế độ 'auto'
    if has_paid and has_free:
        if het_luc > 0:
            da_troi = time.time() - het_luc
            if da_troi < THOI_HAN_KIEM_TRA_CREDIT:
                return ["free"], False
            # Hết thời gian chờ -> dò nhẹ lại key Paid xem đã nạp credit chưa
            return ["paid", "free"], True
        return ["paid", "free"], False

    return (["paid"] if has_paid else ["free"]), False


def _tier_hien_tai() -> str:
    tiers, _ = _thu_tu_tier()
    return tiers[0]


def trang_thai_llm() -> dict[str, Any]:
    """Trả về trạng thái cấu hình và định tuyến Paid <-> Free cho trang Quản trị."""
    with _LOCK:
        st = _doc_trang_thai_file()
    has_paid = bool(_key_cho_tier("paid"))
    has_free = bool(_key_cho_tier("free"))
    het_luc = float(st.get("paid_het_credit_luc", 0.0))
    con_lai = 0
    if het_luc > 0:
        con_lai = max(0, int(THOI_HAN_KIEM_TRA_CREDIT - (time.time() - het_luc)))
    return {
        "che_do": st["che_do"],
        "dang_dung": st["dang_dung"] if (st["dang_dung"] == "free" and has_free) or has_paid else ("free" if has_free else "none"),
        "co_key_paid": has_paid,
        "co_key_free": has_free,
        "paid_het_credit": het_luc > 0,
        "con_lai_giay_thu_lai": con_lai,
        "chu_ky_thu_lai_giay": int(THOI_HAN_KIEM_TRA_CREDIT),
        "ly_do_paid": st.get("ly_do_paid", ""),
    }


def _tao_client(api_key: str) -> genai.Client:
    """Tạo client với timeout 35s và attempts=1 để nhảy model/key tức thì, tránh SDK treo khi 503/429."""
    http_cls = getattr(types, "HttpOptions", None)
    retry_cls = getattr(types, "HttpRetryOptions", None)
    if http_cls is not None and retry_cls is not None:
        try:
            opts = http_cls(timeout=35000, retry_options=retry_cls(attempts=1))
            return genai.Client(api_key=api_key, http_options=opts)
        except Exception:
            pass
    return genai.Client(api_key=api_key)


def get_client(api_key: str | None = None, *, tier: str | None = None) -> genai.Client:
    """Lấy Gemini client theo tier ('paid' | 'free') hoặc theo api_key truyền thẳng."""
    if api_key is not None:
        k = api_key.strip()
        if not k:
            raise RuntimeError("API key Gemini trống.")
        cached = _clients.get(f"custom:{k}")
        if cached and cached[0] == k:
            return cached[1]
        cli = _tao_client(k)
        _clients[f"custom:{k}"] = (k, cli)
        return cli

    t = tier or _tier_hien_tai()
    k = _key_cho_tier(t)
    if not k and tier is None:
        # Dự phòng nếu chỉ cấu hình 1 key bất kỳ
        for fallback_t in ("paid", "free"):
            k = _key_cho_tier(fallback_t)
            if k:
                t = fallback_t
                break
    if not k:
        raise RuntimeError(
            "Thiếu GEMINI_API_KEY (hoặc GEMINI_API_KEY_FREE)! "
            "Vui lòng cấu hình file .env hoặc secrets.toml."
        )

    with _LOCK:
        cached = _clients.get(t)
        if cached and cached[0] == k:
            return cached[1]
        cli = _tao_client(k)
        _clients[t] = (k, cli)
        _danh_sach_tier[t] = None
        _da_chon_tier.setdefault(t, {}).clear()
        return cli


def _lay_client_cho_tier(tier: str, tiers_to_try: list[str]) -> genai.Client:
    # Giữ tương thích với test mock `get_client()` 0 tham số khi chỉ chạy 1 tier mặc định
    if len(_cac_tier_kha_dung()) <= 1 and tier == tiers_to_try[0]:
        return get_client()
    return get_client(tier=tier)


def thu_khoi_phuc_paid_ngay() -> tuple[bool, str]:
    """Kiểm tra ngay key Paid xem đã nạp credit chưa; nếu OK tự chuyển lại chế độ Auto."""
    k_paid = _key_cho_tier("paid")
    if not k_paid:
        return False, "Chưa cấu hình GEMINI_API_KEY trong .env."
    m = chon_model("fast", tier="paid")
    try:
        cli = get_client(tier="paid")
        cli.models.generate_content(
            model=m,
            contents="OK",
            config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=4),
        )
        dat_che_do_llm("auto")
        _danh_dau_tier_thanh_cong("paid")
        return True, f"Key Paid đã hoạt động ({m}). Đã bật lại chế độ Auto giữa 2 key."
    except Exception as e:
        loai, _ = _phan_tich_loi(e)
        if loai == "het_credit":
            _danh_dau_paid_het_credit(str(e)[:200])
            return False, "Key Paid vẫn báo hết credit (402). Hệ thống tiếp tục dùng bản Free."
        if loai == "cho_quota":
            _danh_dau_paid_het_credit(str(e)[:200])
            return False, f"Key Paid đang hết lượt tạm thời ({m}). Tiếp tục dùng bản Free."
        return False, f"Chưa kết nối được key Paid: {str(e)[:180]}"


# =============================================== ĐỌC / GHI FILE NHỚ MODEL
def _doc_file() -> dict:
    if CACHE_MODELS.exists():
        try:
            d = json.loads(CACHE_MODELS.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _doc_tier_cache(tier: str) -> dict:
    d = _doc_file()
    tiers = d.get("tiers")
    if isinstance(tiers, dict) and isinstance(tiers.get(tier), dict):
        return tiers[tier]
    # Tương thích ngược cấu trúc cũ cho tier 'paid'
    if tier == "paid":
        return d
    return {}


def _ghi_json_an_toan(path: Path, data: Any, *, indent: int | None = None) -> None:
    """Ghi tệp JSON nguyên tử (atomic write) để tránh hỏng dữ liệu khi nhiều phiên ghi đồng thời."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tep_tam: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as tf:
            tep_tam = Path(tf.name)
            json.dump(data, tf, ensure_ascii=False, indent=indent)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tep_tam, path)
        tep_tam = None
    except OSError:
        pass
    finally:
        if tep_tam is not None:
            tep_tam.unlink(missing_ok=True)


def _ghi_tier_cache(tier: str, **truong) -> None:
    with _LOCK:
        d = _doc_file()
        tiers = d.setdefault("tiers", {})
        td = tiers.setdefault(tier, {})
        td.update(truong)
        if tier == "paid":
            d.update(truong)
        _ghi_json_an_toan(CACHE_MODELS, d, indent=1)


# ======================================================== SỔ ĐEN MODEL
def so_den(tier: str | None = None) -> dict[str, float]:
    t = tier or _tier_hien_tai()
    with _LOCK:
        sd = _so_den_tier.get(t)
        if sd is None:
            raw = _doc_tier_cache(t).get("bi_chan", {})
            bay_gio = time.time()
            sd = {k: v for k, v in raw.items() if isinstance(v, (int, float)) and bay_gio - v < THOI_HAN_SO_DEN}
            _so_den_tier[t] = sd
        return sd


def chan_model(ten: str, ly_do: str = "", *, tier: str | None = None) -> None:
    t = tier or _tier_hien_tai()
    with _LOCK:
        s = so_den(t)
        s[ten] = time.time()
        ly_do_cu = _doc_tier_cache(t).get("ly_do_chan", {})
        _ghi_tier_cache(t, bi_chan=s, ly_do_chan={**ly_do_cu, ten: ly_do})
        _da_chon_tier.setdefault(t, {}).clear()


def xoa_so_den(tier: str | None = None) -> None:
    with _LOCK:
        targets = [tier] if tier else ["paid", "free"]
        for t in targets:
            _so_den_tier[t] = {}
            _ghi_tier_cache(t, bi_chan={}, ly_do_chan={})
            _da_chon_tier.setdefault(t, {}).clear()


def ly_do_chan(tier: str | None = None) -> dict[str, str]:
    t = tier or _tier_hien_tai()
    sd = so_den(t)
    return {k: v for k, v in _doc_tier_cache(t).get("ly_do_chan", {}).items() if k in sd}


# ====================================================== DÒ MODEL KHẢ DỤNG
def danh_sach_model(lam_moi: bool = False, *, tier: str | None = None) -> list[str]:
    """Tên các model tài khoản này gọi được (đã bỏ tiền tố 'models/')."""
    t = tier or _tier_hien_tai()
    cached_list = _danh_sach_tier.get(t)
    if cached_list is not None and not lam_moi:
        return cached_list
    if not lam_moi:
        d = _doc_tier_cache(t)
        if d.get("models") and time.time() - d.get("ts", 0) < 7 * 24 * 3600:
            _danh_sach_tier[t] = d["models"]
            return d["models"]
    ten: list[str] = []
    try:
        cli = get_client(tier=t)
        for m in cli.models.list():
            n = (getattr(m, "name", "") or "").removeprefix("models/")
            hanh_dong = getattr(m, "supported_actions", None) or []
            if n and (not hanh_dong or "generateContent" in hanh_dong):
                ten.append(n)
    except Exception:
        ten = []
    _danh_sach_tier[t] = ten
    if ten:
        _ghi_tier_cache(t, ts=time.time(), models=ten)
    return ten


def _sinh_van_ban_duoc(ten: str) -> bool:
    return not any(x in ten for x in LOAI_TRU_MODEL)


def _khop(uu_tien: str, co_san: list[str], *, tier: str) -> str | None:
    """Khớp theo tiền tố, bỏ model sinh ảnh/giọng và model trong sổ đen.
    Ưu tiên bản chính thức (tên ngắn, không '-preview'/'-exp')."""
    den = so_den(tier)
    ung_vien = [n for n in co_san
                if n.startswith(uu_tien) and n not in den and _sinh_van_ban_duoc(n)]
    if not ung_vien:
        return None
    ung_vien.sort(key=lambda n: ("preview" in n or "exp" in n, len(n)))
    return ung_vien[0]


def _uu_tien(vai_tro: str) -> list[str]:
    return {"fast": UU_TIEN_FAST, "quality": UU_TIEN_QUALITY, "stt": UU_TIEN_STT}[vai_tro]


def chon_model(vai_tro: str = "fast", *, tier: str | None = None) -> str:
    """vai_tro: 'fast' | 'quality' | 'stt'. Trả về tên model dùng được."""
    ep_cung = {"fast": MODEL_FAST, "quality": MODEL_QUALITY, "stt": MODEL_STT}[vai_tro]
    if ep_cung:
        return ep_cung
    t = tier or _tier_hien_tai()
    da_chon = _da_chon_tier.setdefault(t, {})
    if vai_tro in da_chon:
        return da_chon[vai_tro]

    co_san = danh_sach_model(tier=t)
    den = so_den(t)
    for ut in _uu_tien(vai_tro):
        ten = _khop(ut, co_san, tier=t) if co_san else (ut if ut not in den else None)
        if ten:
            da_chon[vai_tro] = ten
            return ten
    con_lai = [m for m in _uu_tien(vai_tro) if m not in den]
    ten = con_lai[0] if con_lai else _uu_tien(vai_tro)[-1]
    da_chon[vai_tro] = ten
    return ten


def _chon_model_an_toan(vai_tro: str, tier: str, default_tier: str) -> str:
    if tier == default_tier and len(_cac_tier_kha_dung()) <= 1:
        return chon_model(vai_tro)
    return chon_model(vai_tro, tier=tier)


def model_dang_dung(tier: str | None = None) -> dict[str, str]:
    t = tier or _tier_hien_tai()
    return {v: chon_model(v, tier=t) for v in ("fast", "quality", "stt")}


def _model_ke_tiep(vai_tro: str, da_thu: set[str], *, tier: str) -> str | None:
    co_san = danh_sach_model(tier=tier)
    den = so_den(tier)
    da_chon = _da_chon_tier.setdefault(tier, {})
    for ut in _uu_tien(vai_tro):
        ten = _khop(ut, co_san, tier=tier) if co_san else (ut if ut not in den else None)
        if ten and ten not in da_thu and ten not in den:
            da_chon[vai_tro] = ten
            return ten
    return None


# ========================================================= PHÂN LOẠI LỖI
def _phan_tich_loi(e: Exception) -> tuple[str, float]:
    """Trả về (loai, so_giay_can_cho).

    loai: 'het_credit'  -> 402 / hết tiền trả trước / lỗi billing của key hiện tại
          'model_hong'  -> model này vô dụng với key hiện tại, đừng thử lại
          'cho_quota'   -> hết lượt tạm thời, model/key khác có thể còn lượt
          'khac'        -> lỗi mạng / lỗi khác, retry bình thường
    """
    s = str(e)
    thap = s.lower()
    cho = 0.0
    m = re.search(r"retry in ([\d.]+)s", thap) or re.search(r'retryDelay["\':\s]+(\d+)', s)
    if m:
        try:
            cho = float(m.group(1))
        except ValueError:
            cho = 0.0

    # Hết tiền credit (402) / billing bị vô hiệu hóa: mọi model trên cùng project đều từ chối
    if ("prepayment" in thap or "credits are depleted" in thap or "payment required" in thap
            or re.search(r"\b402\b", thap)
            or ("billing" in thap and ("disabled" in thap or "depleted" in thap or "prepay" in thap))):
        return "het_credit", cho

    if ("not_found" in thap or "404" in thap or "no longer available" in thap
            or "permission_denied" in thap or "is not supported" in thap):
        return "model_hong", cho
    # Model không hiểu response_schema / JSON mode -> model khác sẽ hiểu
    if "invalid_argument" in thap and ("schema" in thap or "response_mime" in thap
                                       or "json" in thap):
        return "model_hong", cho
    if ("503" in thap or "504" in thap or "unavailable" in thap or "overloaded" in thap
            or "high demand" in thap or "deadline_exceeded" in thap
            or "deadline expired" in thap or "timed out" in thap):
        return "tam_ban", cho
    if "429" in thap or "resource_exhausted" in thap or "quota" in thap:
        # "limit: 0" = gói này KHÔNG có suất nào cho model đó -> chờ vô ích
        if re.search(r"limit:\s*0\b", thap):
            return "model_hong", cho
        return "cho_quota", cho
    return "khac", cho


# ============================================================== GỌI MODEL
def _key(*parts: Any) -> str:
    return hashlib.sha256("||".join(map(str, parts)).encode("utf-8")).hexdigest()[:32]


class LoiQuota(RuntimeError):
    """Hết credit hoặc hết lượt gọi API."""


def goi_gemini_raw(
    contents: Any,
    *,
    system: str | None = None,
    model: str | None = None,
    vai_tro: str = "fast",
    schema: dict | None = None,
    temperature: float = 0.2,
    max_retry: int = 8,
    max_output_tokens: int | None = None,
) -> str:
    """Gọi Gemini dùng chung cho cả text và STT đa phương thức, tự động chuyển Paid <-> Free."""
    tiers_to_try, dang_probe_paid = _thu_tu_tier()

    cfg: dict[str, Any] = {"temperature": temperature}
    if system:
        cfg["system_instruction"] = system
    if schema:
        cfg["response_mime_type"] = "application/json"
        cfg["response_schema"] = schema
    if max_output_tokens is not None:
        cfg["max_output_tokens"] = max_output_tokens

    last_err: Exception | None = None
    loai_cuoi = "khac"
    tat_ca_da_thu: set[str] = set()

    for idx_t, tier in enumerate(tiers_to_try):
        co_tier_tiep = idx_t + 1 < len(tiers_to_try)
        ten_model = model or _chon_model_an_toan(vai_tro, tier, tiers_to_try[0])
        da_thu: set[str] = set()
        # Khi dò lại Paid và đã có Free dự phòng -> chỉ thử 1 lần nhanh để không làm chậm người dùng
        so_vong = 1 if (dang_probe_paid and tier == "paid" and co_tier_tiep) else max_retry

        for _ in range(so_vong):
            try:
                client = _lay_client_cho_tier(tier, tiers_to_try)
                resp = client.models.generate_content(
                    model=ten_model, contents=contents,
                    config=types.GenerateContentConfig(**cfg),
                )
                text = (resp.text or "").strip()
                _danh_dau_tier_thanh_cong(tier)
                return text

            except Exception as e:
                last_err = e
                da_thu.add(ten_model)
                tat_ca_da_thu.add(f"{tier}:{ten_model}")
                loai, cho = _phan_tich_loi(e)
                loai_cuoi = loai

                if loai == "het_credit":
                    if tier == "paid":
                        _danh_dau_paid_het_credit(str(e)[:200])
                    break  # Sang key dự phòng ngay (nếu có), không thử lặp model cùng project

                if loai == "tam_ban":
                    if model is None:
                        ke = _model_ke_tiep(vai_tro, da_thu, tier=tier)
                        if ke:
                            ten_model = ke
                            continue
                    if co_tier_tiep:
                        break
                    time.sleep(1.0)
                    continue

                if model is not None:        # người gọi ép cứng model -> không đổi
                    if co_tier_tiep and loai == "cho_quota":
                        break
                    if loai == "cho_quota" and cho:
                        time.sleep(min(cho, CHO_TOI_DA))
                        continue
                    time.sleep(1.0)
                    continue

                if loai == "model_hong":
                    chan_model(ten_model, str(e)[:200], tier=tier)
                    ke = _model_ke_tiep(vai_tro, da_thu, tier=tier)
                    if ke:
                        ten_model = ke
                        continue             # đổi model, thử lại ngay
                    break

                if loai == "cho_quota":
                    if dang_probe_paid and tier == "paid" and co_tier_tiep:
                        _danh_dau_paid_het_credit(str(e)[:200])
                        break
                    ke = _model_ke_tiep(vai_tro, da_thu, tier=tier)
                    if ke:
                        ten_model = ke
                        continue
                    if co_tier_tiep:
                        if tier == "paid":
                            _danh_dau_paid_het_credit(str(e)[:200])
                        break                # hết lượt ở key này -> chuyển ngay sang key Free
                    if cho and cho <= CHO_TOI_DA:
                        time.sleep(cho + 1)
                        da_thu.discard(ten_model)
                        continue
                    break

                time.sleep(1.2)

    ds = ", ".join(sorted(tat_ca_da_thu))
    if loai_cuoi in ("cho_quota", "het_credit"):
        bo_sung = (
            " (chưa cấu hình GEMINI_API_KEY_FREE dự phòng)"
            if not _key_cho_tier("free") else " (đã thử cả key Free dự phòng)"
        )
        raise LoiQuota(
            f"Tài khoản Gemini đã hết credit/lượt gọi ({ds}){bo_sung}. "
            f"Chờ ít phút hoặc nạp credit trên AI Studio."
        ) from last_err
    if loai_cuoi == "model_hong":
        raise RuntimeError(
            f"Không còn model nào dùng được cho vai trò '{vai_tro}' "
            f"(đã thử: {ds}). Chạy `python tools/liet_ke_model.py` để xem tài khoản "
            f"của bạn gọi được model nào, rồi ép cứng bằng biến môi trường "
            f"LGB_MODEL_{vai_tro.upper()}."
        ) from last_err
    raise RuntimeError(f"Gemini thất bại (đã thử: {ds}): {last_err}")


def goi_gemini(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    vai_tro: str = "fast",
    schema: dict | None = None,
    temperature: float = 0.2,
    max_retry: int = 4,
    cache_dir: Path | None = CACHE_SIMPLIFIED,
    cache_tag: str = "gen",
) -> str:
    """Gọi Gemini, trả về text (hoặc JSON string nếu có schema)."""
    ck = _key(cache_tag, vai_tro, system, prompt,
              json.dumps(schema, sort_keys=True) if schema else "")
    cfile = (cache_dir / f"{cache_tag}_{ck}.json") if cache_dir else None
    if cfile and cfile.exists():
        try:
            cached = json.loads(cfile.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("text"), str):
                return cached["text"]
        except (OSError, ValueError, TypeError):
            pass

    text = goi_gemini_raw(
        prompt,
        system=system,
        model=model,
        vai_tro=vai_tro,
        schema=schema,
        temperature=temperature,
        max_retry=max_retry,
    )
    if cfile and text:
        ten_model = model or chon_model(vai_tro)
        _ghi_json_an_toan(
            cfile,
            {"text": text, "model": ten_model, "ts": time.time()},
        )
    return text


def goi_gemini_json(prompt: str, *, schema: dict, **kw) -> dict:
    txt = goi_gemini(prompt, schema=schema, **kw)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        s, e = txt.find("{"), txt.rfind("}")
        if s >= 0 and e > s:
            return json.loads(txt[s:e + 1])
        raise
