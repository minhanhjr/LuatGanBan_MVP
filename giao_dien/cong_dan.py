# -*- coding: utf-8 -*-
"""Cổng người dân — hỏi đáp thủ tục bằng giọng nói.

Nguyên tắc giao diện (voice-first):
- MỘT nút. Bà con bấm micro, nói, bấm dừng — hệ thống tự chạy hết chuỗi,
    không có nút "xử lý" thứ hai.
- Không hiện con số kỹ thuật. Bà con không cần biết "độ tin cậy 10%";
    họ chỉ cần biết máy nghe rõ hay chưa. Mọi chỉ số dời vào mục dành cho
    cán bộ ở cuối trang.
- Chữ nào cũng có loa. Người không đọc được vẫn phải dùng được trọn vẹn,
    nên mọi nội dung trả lời đều kèm trình phát tiếng.
- Gõ chữ là đường phụ, đặt cuối trang, cỡ nhỏ.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os as _os
import time
from datetime import datetime
from html import escape as _escape_html
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import html as _html

# Chống trình duyệt tự dịch tiếng Việt sang tiếng Anh làm mất chữ
st.markdown('<html lang="vi"></html>', unsafe_allow_html=True)

from core import auth, kb
from core.config import (DANH_MUC_THU_TUC, HMONG_ORTHOGRAPHY,
                         NGUONG_TU_TIN, TTS_HMONG_PROVIDER)
from core.llm import LoiQuota, chon_model
from core import ngon_ngu as NN
from core.router import dinh_tuyen
from core.simplify import CAU_HOI_MAC_DINH, don_gian_hoa, thanh_van_ban_doc
from core.stt import nghe
from core.translate import (CAU_HINH_DICH_CHUNG, dich_ngon_ngu,
                            dich_sang_mong, dich_sang_tay,
                            dich_sang_viet_tu)
from core.tts import (NHAN_TANG, phat_ngon_ngu, phat_tieng_mong,
                      phat_tieng_tay, tts_tieng_viet)
from giao_dien.van_ban_ui import (doc_dieu_khoan_ai_ngoai,
                                  hien_thi_dieu_khoan_ai_ngoai)

try:
    from core.config import DATA as _DATA_DIR
except ImportError:
    _DATA_DIR = Path(__file__).resolve().parent.parent / "data"

LINK_MESSENGER = "https://m.me/1231078760088554"

# Tích hợp kết nối CSDL PostgreSQL an toàn để lọc bài đã duyệt (SEC-04 / CT-01)
try:
    from core.database import lay_danh_sach_thu_tuc_cho_nguoi_dan as _db_lay_ds_nguoi_dan

    def lay_danh_sach_thu_tuc_cho_nguoi_dan(tu_khoa: str = ""):
        try:
            return _db_lay_ds_nguoi_dan(tu_khoa)
        except Exception:
            return []
except ImportError:
    lay_danh_sach_thu_tuc_cho_nguoi_dan = None

ss = st.session_state
ss.setdefault("danh_sach_yeu_cau", [])
ss.setdefault("ket_qua", None)
ss.setdefault("cau_noi", "")
ss.setdefault("audio_da_xu_ly", "")

if not kb.load_kb():
    st.error(
        "**Kho dữ liệu trống.** Hãy kiểm tra lại kết nối Cơ sở dữ liệu PostgreSQL."
    )
    st.stop()


# ==========================================================================
# GHI NHẬT KÝ PHẢN HỒI & TRA CỨU KHÔNG ĐỊNH DANH (IS-02 / KT12 / TUÂN THỦ R6)
# ==========================================================================
def _ghi_phan_hoi_khong_dinh_danh(loai: str, kq: dict) -> None:
    """Ghi yêu cầu hỗ trợ / đánh giá vào vùng bền vững (data/cache/ben_vung/phan_hoi.jsonl).
    Tuyệt đối KHÔNG lưu giọng nói, KHÔNG lưu câu nói gốc hay thông tin định danh (R6).
    """
    try:
        from core.kpi import ghi_nhat_ky_khong_dinh_danh, ghi_phan_hoi_khong_dinh_danh
        tt = kq.get("thu_tuc")
        tuyen = kq.get("tuyen") or {}
        now = datetime.now()
        ban_ghi = {
            "thoi_gian": now.strftime("%Y-%m-%d %H:%M:%S"),
            "ngay": now.strftime("%Y-%m-%d"),
            "loai": loai,
            "ma_thu_tuc": tt.ma_thu_tuc if tt else "",
            "ten_thu_tuc": tt.ten if tt else tuyen.get("ten_nhom", "VẤN ĐỀ KHÁC"),
            "ngon_ngu": kq.get("ma_ngon_ngu", "viet"),
            "tin_cay": round(float(tuyen.get("tin_cay_thu_tuc", 0)), 2),
        }
        ghi_phan_hoi_khong_dinh_danh(ban_ghi)
        try:
            ghi_nhat_ky_khong_dinh_danh(
                hanh_dong="phan_hoi",
                ma_thu_tuc=ban_ghi.get("ma_thu_tuc", ""),
                ten_thu_tuc=ban_ghi.get("ten_thu_tuc", ""),
                ngon_ngu=ban_ghi.get("ngon_ngu", ""),
                ket_qua=ban_ghi.get("loai", ""),
            )
        except Exception:
            pass
    except Exception:
        pass


def _ghi_tra_cuu_khong_dinh_danh(
    *,
    ngon_ngu: str,
    ket_qua: str,
    thoi_gian_ms: int,
    ma_thu_tuc: str = "",
    ten_thu_tuc: str = "",
) -> None:
    """Ghi lượt tra cứu không định danh phục vụ KPI M1/M3 & Top thủ tục (KT12, R6).
    Tuyệt đối KHÔNG ghi câu nói gốc (`cau_noi`), giọng nói hay thông tin cá nhân.
    """
    try:
        if auth.nguoi_dang_nhap():
            return
        from core.kpi import ghi_nhat_ky_khong_dinh_danh
        ghi_nhat_ky_khong_dinh_danh(
            hanh_dong="tra_cuu",
            ma_thu_tuc=ma_thu_tuc,
            ten_thu_tuc=ten_thu_tuc,
            ngon_ngu=ngon_ngu or "viet",
            ket_qua=ket_qua,
            thoi_gian_ms=thoi_gian_ms,
        )
    except Exception:
        pass


# ==========================================================================
# ĐIỀU HƯỚNG TRANG GIỚI THIỆU & ĐIỀU KHOẢN SỬ DỤNG
# ==========================================================================
khung_lienket = st.container(key="lgb-lienket-nguoidan")
col_btn_gt, col_btn_dk = khung_lienket.columns(2)
with col_btn_gt:
    st.page_link("giao_dien/gioi_thieu.py", label="Giới thiệu dự án", icon="📖")
with col_btn_dk:
    st.page_link("giao_dien/dieu_khoan.py", label="Điều khoản sử dụng", icon="📜")

st.markdown("---")


# ==========================================================================
# HÀM CÓ CACHE
# ==========================================================================
@st.cache_data(ttl=3600, show_spinner=False)
def _dinh_tuyen(cau_noi: str) -> dict:
    r = dinh_tuyen(cau_noi)
    r["_key"] = r["thu_tuc"].key if r["thu_tuc"] else ""
    r.pop("thu_tuc", None)
    return r


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _don_gian_hoa(key: str, cau_hoi: str) -> dict:
    return don_gian_hoa(kb.theo_key(key), cau_hoi)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _dich_mong(text: str) -> dict:
    return dich_sang_mong(text)


PHIEN_BAN_DICH_TAY = 2


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _dich_tay(text: str, phien_ban: int = PHIEN_BAN_DICH_TAY) -> str:
    return dich_sang_tay(text)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _dich_ngon_ngu_cache(text: str, ma_ngon_ngu: str) -> str:
    return dich_ngon_ngu(text, ma_ngon_ngu)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _tts_vi(text: str) -> str:
    try:
        p = tts_tieng_viet(text)
        return str(p) if p else ""
    except Exception:
        return ""


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _audio_b64(duong_dan: str) -> tuple[str, str]:
    p = Path(duong_dan)
    if not p.exists():
        return "", ""
    raw = p.read_bytes()
    if raw[:4] == b"OggS":
        mime = "audio/ogg"
    elif len(raw) >= 8 and raw[4:8] == b"ftyp":
        mime = "audio/mp4"
    elif raw[:4] == b"RIFF":
        mime = "audio/wav"
    elif raw[:3] == b"ID3" or (len(raw) >= 2 and raw[0] == 0xFF and (raw[1] & 0xE0) == 0xE0):
        mime = "audio/mpeg"
    else:
        ext = p.suffix.lower()
        mime = (
            "audio/mpeg" if ext == ".mp3"
            else ("audio/mp4" if ext in (".m4a", ".mp4")
                  else ("audio/ogg" if ext in (".ogg", ".opus") else "audio/wav"))
        )
    return base64.b64encode(raw).decode(), mime


def _render_html_nhung(markup: str, *, height: int, alt: str | None = None) -> None:
    """Ưu tiên st.iframe (Streamlit >=1.57), tự lùi về components.html trên bản cũ."""
    if hasattr(st, "iframe"):
        st.iframe(markup, height=height, alt=alt)
    else:
        _html(markup, height=height)


_SVG_LOA = ('<svg width="38" height="38" viewBox="0 0 24 24" fill="white">'
            '<path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05'
            'c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 '
            '5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>')
_SVG_DUNG = ('<svg width="34" height="34" viewBox="0 0 24 24" fill="white">'
             '<path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>')


def nut_loa(duong_dan, *, nhan: str, tu_phat: bool = False) -> bool:
    if not duong_dan:
        return False
    b64, mime = _audio_b64(str(duong_dan))
    if not b64:
        return False

    nhan_an_toan = _escape_html(str(nhan))
    tu_phat_js = ("a.play().then(function(){}).catch(function(){"
                  "tt.textContent='Bấm vào loa để nghe';});") if tu_phat else ""
    markup = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<style>
  html, body {{ margin: 0; padding: 0; overflow: hidden; background: transparent; }}
</style>
</head>
<body>
<div style="display:flex;align-items:center;gap:16px;
            font-family:'Times New Roman',Times,serif;padding:4px 0;">
  <button id="b" aria-label="Nghe" style="
      width:76px;height:76px;min-width:76px;border-radius:50%;border:4px solid #cfe0f7;
      background:#0B4F9E;cursor:pointer;display:flex;align-items:center;
      justify-content:center;box-shadow:0 4px 14px rgba(11,79,158,.35);
      transition:transform .15s;"></button>
  <div>
    <div style="font-size:19px;font-weight:bold;color:#0B4F9E;">{nhan_an_toan}</div>
    <div id="tt" style="font-size:14px;color:#666;margin-top:2px;">Bấm để nghe</div>
  </div>
  <audio id="a" src="data:{mime};base64,{b64}" preload="auto"></audio>
</div>
<script>
(function(){{
  var a=document.getElementById('a'), b=document.getElementById('b'),
      tt=document.getElementById('tt');
  var LOA=`{_SVG_LOA}`, DUNG=`{_SVG_DUNG}`;
  function ve(dangPhat){{ b.innerHTML = dangPhat ? DUNG : LOA; }}

  var ID = Math.random().toString(36).slice(2);
  var kenh = null;
  try {{ kenh = new BroadcastChannel('lgb-loa'); }} catch(e) {{}}
  if (kenh) {{
    kenh.onmessage = function(ev){{ if (ev.data !== ID && !a.paused) {{ a.pause(); }} }};
  }}
  function imCacLoaKhac(){{
    if (kenh) {{ try {{ kenh.postMessage(ID); }} catch(e) {{}} }}
    try {{
      var ds = [];
      var khung = window.parent.document.querySelectorAll('iframe');
      for (var i = 0; i < khung.length; i++) {{
        try {{
          var d = khung[i].contentDocument;
          if (d && d !== document) {{ ds = ds.concat([].slice.call(d.querySelectorAll('audio'))); }}
        }} catch(e) {{}}
      }}
      ds = ds.concat([].slice.call(window.parent.document.querySelectorAll('audio')));
      ds.forEach(function(x){{ if (x !== a && !x.paused) {{ x.pause(); }} }});
    }} catch(e) {{}}
  }}
  ve(false);
  b.onclick=function(){{ if(a.paused){{a.play();}} else {{a.pause();}} }};
  b.onmousedown=function(){{ b.style.transform='scale(.94)'; }};
  b.onmouseup=function(){{ b.style.transform='scale(1)'; }};
  a.onplay =function(){{ imCacLoaKhac(); ve(true);  tt.textContent='Đang đọc…'; }};
  a.onpause=function(){{ ve(false); tt.textContent='Bấm để nghe lại'; }};
  a.onended=function(){{ ve(false); tt.textContent='Bấm để nghe lại'; }};
  {tu_phat_js}
}})();
</script>
</body>
</html>"""
    _render_html_nhung(markup, height=100, alt=str(nhan))
    return True


def loa(text: str, *, nhan: str = "Nghe", tu_phat: bool = False) -> None:
    if not (text or "").strip():
        return
    p = _tts_vi(text)
    if p:
        nut_loa(p, nhan=nhan, tu_phat=tu_phat)


def _loa_he_thong(sys_key: str, text_vi: str, *, nhan: str = "Nghe lời nhắc", tu_phat: bool = False) -> None:
    """Ưu tiên phát file thu âm câu hệ thống bản địa thật (Mông .m4a / Dao .opus) khi có."""
    ma_nn = ss.get("ma_ngon_ngu", "mong")
    if ma_nn and ma_nn != NN.MA_TIENG_VIET:
        try:
            idx_path = _DATA_DIR / "audio_bank" / "index.json"
            if idx_path.exists():
                idx = json.loads(idx_path.read_text(encoding="utf-8"))
                rel = (idx.get(f"he_thong_{ma_nn}") or {}).get(sys_key, "")
                if rel:
                    p = _DATA_DIR / "audio_bank" / rel
                    if p.exists():
                        nn = NN.theo_ma(ma_nn)
                        ten_nn = nn.ten.lower() if nn else ma_nn
                        nut_loa(str(p), nhan=f"{nhan} ({ten_nn})", tu_phat=tu_phat)
                        return
        except Exception:
            pass
    loa(text_vi, nhan=nhan, tu_phat=tu_phat)


# ==========================================================================
# PIPELINE
# ==========================================================================
def _thong_diep_loi(e: Exception) -> str:
    if isinstance(e, LoiQuota):
        return ("Máy đang bận, bà con chờ vài phút rồi hỏi lại nhé. "
                "Hoặc chọn thủ tục ở mục **Cách khác** cuối trang.")
    s = str(e)
    if "GEMINI_API_KEY" in s:
        return "Máy chưa được cài đặt xong. Bà con báo cán bộ giúp nhé."
    if "model" in s.lower() and ("404" in s or "not_found" in s.lower()):
        return "Máy đang bảo trì. Bà con báo cán bộ giúp nhé."
    return "Máy đang bận. Bà con thử lại sau ít phút nhé."


def _them_tieng_mong(box, kq: dict, tt, *, la_tieng_chon: bool) -> None:
    box.write("Đang chuẩn bị hướng dẫn tiếng Mông…")
    t = time.perf_counter()
    try:
        kq["mong"] = _dich_mong(kq["kich_ban"])
        kq["thoi_gian"]["dich_mong"] = time.perf_counter() - t

        t = time.perf_counter()
        audio, tang = phat_tieng_mong(kq["mong"]["rpa"], key=tt.key)
        kq["thoi_gian"]["tts_mong"] = time.perf_counter() - t
        kq["audio_mong"] = str(audio) if audio else ""
        kq["tang_tts"] = tang
    except Exception as e:
        kq["_loi_mong"] = str(e)
        from core.tts import tts_audio_bank
        p_bank = tts_audio_bank("", key=tt.key, ma_ngon_ngu="mong")
        if p_bank is not None:
            kq["audio_mong"] = str(p_bank)
            kq["tang_tts"] = "audio_bank"
        elif la_tieng_chon:
            kq["canh_bao"] = "Phần tiếng Mông chưa sẵn sàng, bà con nghe tạm tiếng Việt nhé."


def _them_tieng_tay(box, kq: dict, tt=None, *, la_tieng_chon: bool) -> None:
    box.write("Đang dịch sang tiếng Tày…")
    t = time.perf_counter()
    try:
        kq["tay"] = _dich_tay(kq["kich_ban"])
        kq["thoi_gian"]["dich_tay"] = time.perf_counter() - t
        try:
            kq["model_dich_tay"] = chon_model("quality")
        except Exception:
            pass

        t = time.perf_counter()
        audio, tang = phat_tieng_tay(kq["tay"], key=tt.key if tt else None)
        kq["thoi_gian"]["tts_tay"] = time.perf_counter() - t
        kq["audio_tay"] = str(audio) if audio else ""
        kq["tang_tts_tay"] = tang
    except Exception as e:
        if la_tieng_chon:
            kq["canh_bao"] = "Phần tiếng Tày chưa sẵn sàng, bà con nghe tạm tiếng Việt nhé."
        kq["_loi_tay"] = str(e)


def _them_tieng_dao(box, kq: dict, tt, *, la_tieng_chon: bool) -> None:
    box.write("Đang tìm bản thu âm tiếng Dao…")
    t = time.perf_counter()
    audio, tang = phat_ngon_ngu("", ma_ngon_ngu="dao", key=tt.key)
    kq["thoi_gian"]["tts_dao"] = time.perf_counter() - t
    kq["audio_dao"] = str(audio) if audio else ""
    kq["tang_tts_dao"] = tang
    if not audio and la_tieng_chon:
        kq["canh_bao"] = "Thủ tục này chưa có bản thu âm tiếng Dao, bà con nghe tạm tiếng Việt nhé."


def _them_tieng_chung(box, kq: dict, tt, *, ma_ngon_ngu: str, la_tieng_chon: bool) -> None:
    nn = NN.theo_ma(ma_ngon_ngu)
    ten = nn.ten if nn else ma_ngon_ngu
    box.write(f"Đang dịch sang {ten.lower()}…")
    t = time.perf_counter()
    try:
        ban_dich = _dich_ngon_ngu_cache(kq["kich_ban"], ma_ngon_ngu)
        kq["thoi_gian"][f"dich_{ma_ngon_ngu}"] = time.perf_counter() - t
        kq.setdefault("ban_dich", {})[ma_ngon_ngu] = ban_dich

        t = time.perf_counter()
        audio, tang = phat_ngon_ngu(ban_dich, ma_ngon_ngu=ma_ngon_ngu, key=tt.key)
        kq["thoi_gian"][f"tts_{ma_ngon_ngu}"] = time.perf_counter() - t
        kq[f"audio_{ma_ngon_ngu}"] = str(audio) if audio else ""
        kq[f"tang_tts_{ma_ngon_ngu}"] = tang
        if not audio and la_tieng_chon:
            kq["canh_bao"] = f"Phần giọng nói {ten.lower()} cho thủ tục này chưa sẵn sàng, bà con xem chữ hoặc nghe tiếng Việt nhé."
    except Exception as e:
        if la_tieng_chon:
            kq["canh_bao"] = f"Phần {ten.lower()} chưa sẵn sàng, bà con nghe tạm tiếng Việt nhé."
        kq[f"_loi_{ma_ngon_ngu}"] = str(e)


_XU_LY_TIENG = {
    "mong": _them_tieng_mong,
    "tay": _them_tieng_tay,
    "dao": _them_tieng_dao,
}


def chay_pipeline(cau_noi: str, *, phat_giong_mong: bool = True,
                  ngon_ngu_chon: str = "mong",
                  cac_tieng: list[str] | None = None) -> dict:
    if cac_tieng is None:
        cac_tieng = [ngon_ngu_chon]
    t0 = time.perf_counter()
    kq: dict = {"cau_noi": cau_noi, "thoi_gian": {}}

    with st.status("Đang tìm hướng dẫn cho bà con…", expanded=False) as box:
        box.write("Đang xem bà con cần làm việc gì…")
        t = time.perf_counter()
        try:
            tuyen = _dinh_tuyen(cau_noi)
        except Exception as e:
            kq["loi"] = _thong_diep_loi(e)
            _ghi_tra_cuu_khong_dinh_danh(
                ngon_ngu=ngon_ngu_chon,
                ket_qua="loi",
                thoi_gian_ms=int((time.perf_counter() - t0) * 1000),
            )
            box.update(label="Chưa xong", state="error", expanded=False)
            return kq
        kq["thoi_gian"]["dinh_tuyen"] = time.perf_counter() - t
        kq["tuyen"] = tuyen
        tt = kb.theo_key(tuyen["_key"]) if tuyen["_key"] else None
        kq["thu_tuc"] = tt

        if tuyen["can_can_bo"] or tt is None:
            _ghi_tra_cuu_khong_dinh_danh(
                ten_thu_tuc=tuyen.get("ten_nhom", "VẤN ĐỀ KHÁC"),
                ngon_ngu=ngon_ngu_chon,
                ket_qua="can_can_bo",
                thoi_gian_ms=int((time.perf_counter() - t0) * 1000),
            )
            box.update(label="Cần cán bộ hỗ trợ", state="complete", expanded=False)
            return kq
        box.write(f"Đúng việc: {tt.ten}")

        box.write("Đang đọc hướng dẫn của Nhà nước…")
        t = time.perf_counter()
        try:
            kq["don_gian"] = _don_gian_hoa(tt.key, CAU_HOI_MAC_DINH)
        except Exception as e:
            kq["loi"] = _thong_diep_loi(e)
            _ghi_tra_cuu_khong_dinh_danh(
                ma_thu_tuc=tt.ma_thu_tuc,
                ten_thu_tuc=tt.ten,
                ngon_ngu=ngon_ngu_chon,
                ket_qua="loi",
                thoi_gian_ms=int((time.perf_counter() - t0) * 1000),
            )
            box.update(label="Chưa xong", state="error", expanded=False)
            return kq
        kq["thoi_gian"]["don_gian_hoa"] = time.perf_counter() - t
        kq["kich_ban"] = thanh_van_ban_doc(kq["don_gian"])

        box.write("Đang chuẩn bị giọng đọc…")
        kq["audio_viet"] = _tts_vi(kq["kich_ban"])

        if phat_giong_mong:
            for ma in cac_tieng:
                if ma == NN.MA_TIENG_VIET:
                    continue
                xu_ly = _XU_LY_TIENG.get(ma)
                if xu_ly:
                    xu_ly(box, kq, tt, la_tieng_chon=(ma == ngon_ngu_chon))
                elif ma in CAU_HINH_DICH_CHUNG:
                    _them_tieng_chung(box, kq, tt, ma_ngon_ngu=ma,
                                      la_tieng_chon=(ma == ngon_ngu_chon))

        kq["thoi_gian"]["tong"] = time.perf_counter() - t0
        _ghi_tra_cuu_khong_dinh_danh(
            ma_thu_tuc=tt.ma_thu_tuc,
            ten_thu_tuc=tt.ten,
            ngon_ngu=ngon_ngu_chon,
            ket_qua="ok" if kq["don_gian"].get("_da_duyet") else "cho_duyet",
            thoi_gian_ms=int(kq["thoi_gian"]["tong"] * 1000),
        )
        box.update(label="Đã có hướng dẫn cho bà con", state="complete", expanded=False)
    return kq


def xu_ly_cau_noi(van_ban: str) -> None:
    ss.cau_noi = van_ban
    ma = ss.get("ma_ngon_ngu", "mong")
    cac = list(ss.get("cac_ngon_ngu") or [ma])
    kq = chay_pipeline(van_ban, ngon_ngu_chon=ma, cac_tieng=cac)
    kq["la_tieng_mong"] = ma == "mong"
    kq["ma_ngon_ngu"] = ma
    kq["cac_ngon_ngu"] = cac
    ss.ket_qua = kq


# ==========================================================================
# 1. CHỌN TIẾNG
# ==========================================================================
_DS_TIENG = NN.dang_dung()
_MA_THEO_NHAN = {n.nhan: n.ma for n in _DS_TIENG}
_MAC_DINH = [n.nhan for n in _DS_TIENG if n.ma in NN.MAC_DINH] or [_DS_TIENG[0].nhan]

st.html("""<style>
  .st-key-lgb-chon-tieng { max-width: 560px; margin: 0 auto; }
  .st-key-lgb-chon-tieng label p { font-size: 18px !important; font-weight: bold !important;
                                   color: #003366 !important; text-align: center; }
  .st-key-lgb-chon-tieng [data-baseweb="select"] > div { min-height: 52px; font-size: 18px; }
  .st-key-lgb-chon-tieng [data-baseweb="tag"] { font-size: 17px !important; height: auto !important;
                                               padding: 6px 10px !important; }
</style>""")
try:
    _khung_chon = st.container(key="lgb-chon-tieng")
except TypeError:
    _khung_chon = st.container()

chon = _khung_chon.multiselect(
    "Bà con nghe bằng tiếng gì? (chọn được nhiều tiếng)",
    options=list(_MA_THEO_NHAN),
    default=_MAC_DINH,
    key="chon_ngon_ngu",
    placeholder="Bấm vào đây để chọn tiếng",
    help="Tiếng chọn đầu tiên là tiếng bà con nói. Các tiếng sau để nghe thêm.",
)
if not chon:
    _khung_chon.caption("Chưa chọn tiếng nào, máy sẽ dùng tiếng Việt.")

cac_ngon_ngu = [_MA_THEO_NHAN[x] for x in chon] or [NN.MA_TIENG_VIET]
ma_ngon_ngu = cac_ngon_ngu[0]
la_tieng_mong = ma_ngon_ngu == "mong"
ss.la_tieng_mong = la_tieng_mong
ss.ma_ngon_ngu = ma_ngon_ngu
ss.cac_ngon_ngu = cac_ngon_ngu

# ==========================================================================
# 2. MỘT NÚT DUY NHẤT
# ==========================================================================
st.markdown(
    '<div style="text-align:center;font-size:26px;font-weight:bold;'
    'color:#003366;margin:10px 0 2px 0;">Bấm vào đây để nói</div>',
    unsafe_allow_html=True,
)

audio_in = st.audio_input("Bấm micro để nói", label_visibility="collapsed")

if audio_in is not None:
    raw = audio_in.getvalue()
    van_tay = hashlib.sha256(raw).hexdigest()[:16]
    if van_tay != ss.audio_da_xu_ly and len(raw) > 50:
        ss.audio_da_xu_ly = van_tay
        with st.spinner("Đang nghe bà con nói…"):
            van_ban, _nguon = nghe(audio_in, tieng_mong=la_tieng_mong,
                                    ngon_ngu=ma_ngon_ngu)
        if not van_ban:
            st.error("Máy chưa nghe rõ, bà con bấm nói lại nhé.")
            _loa_he_thong("sys_unclear_stt", "Máy chưa nghe rõ, bà con bấm nói lại nhé.",
                          nhan="Nghe lại lời nhắc", tu_phat=True)
        else:
            if ma_ngon_ngu != NN.MA_TIENG_VIET:
                dong_vi = [l for l in van_ban.splitlines() if l.startswith("VI:")]
                if dong_vi:
                    van_ban = dong_vi[0][3:].strip()
                else:
                    van_ban = dich_sang_viet_tu(van_ban, ma_ngon_ngu)
            st.success(f"Bà con nói: *{van_ban}*")
            xu_ly_cau_noi(van_ban)
    elif 0 < len(raw) <= 50:
        st.warning("Bà con bấm micro rồi nói rõ hơn một chút nhé.")


# ==========================================================================
# 3. KẾT QUẢ, ĐÁNH GIÁ & KẾT NỐI CÁN BỘ
# ==========================================================================
def khung_danh_gia_cau_tra_loi(kq: dict) -> None:
    """Nút đánh giá Hiểu được / Chưa hiểu (IS-02) để đo KPI M2."""
    tt = kq.get("thu_tuc")
    ma_phien = hashlib.md5(
        f"{tt.key if tt else ''}_{kq.get('cau_noi', '')}".encode("utf-8")
    ).hexdigest()[:10]
    khoa_da_dg = f"da_danh_gia_{ma_phien}"

    st.markdown("---")
    st.markdown("**Bà con nghe có hiểu hướng dẫn này không?**")
    c_hieu, c_chua = st.columns(2)
    with c_hieu:
        if st.button("👍 Hiểu được", key=f"btn_hieu_{ma_phien}", use_container_width=True):
            if not ss.get(khoa_da_dg):
                _ghi_phan_hoi_khong_dinh_danh("danh_gia_hieu", kq)
                ss[khoa_da_dg] = "hieu"
            st.rerun()
    with c_chua:
        if st.button("👎 Chưa hiểu", key=f"btn_chua_{ma_phien}", use_container_width=True):
            if not ss.get(khoa_da_dg):
                _ghi_phan_hoi_khong_dinh_danh("danh_gia_chua_hieu", kq)
                ss[khoa_da_dg] = "chua_hieu"
            st.rerun()

    trang_thai_dg = ss.get(khoa_da_dg)
    if trang_thai_dg == "hieu":
        st.success("✅ Cảm ơn bà con! Rất vui vì hướng dẫn dễ hiểu.")
    elif trang_thai_dg == "chua_hieu":
        st.info("🙏 Cảm ơn bà con. Bà con có thể bấm nghe lại hoặc nhắn tin hỏi cán bộ bên dưới nhé.")


LINK_CHATGPT = "https://chatgpt.com/"
LINK_GEMINI = "https://gemini.google.com/"
KHOA_DONG_Y_AI_NGOAI = "is20_dong_y"


def nut_nghe_canh_bao(noi_dung: str, *, key: str) -> None:
    """Chỉ tạo và tải âm thanh khi người dùng yêu cầu nghe."""
    if not st.button("🔊 Nghe điều khoản", key=key, use_container_width=True):
        return
    try:
        with st.spinner("Đang chuẩn bị lời nhắc…"):
            duong_dan = tts_tieng_viet(noi_dung, tag="canh_bao_ai_ngoai")
        tep = Path(duong_dan) if duong_dan else None
        if tep and tep.is_file() and tep.stat().st_size > 0:
            st.audio(str(tep), format="audio/mpeg", autoplay=True)
            st.caption("Nếu chưa nghe thấy, bà con bấm nút phát trên thanh âm thanh.")
            return
    except Exception:
        pass
    st.info("Chưa phát được lời nhắc. Bà con vui lòng đọc nội dung bên trên hoặc nhờ cán bộ hỗ trợ.")


def _chap_nhan_dieu_khoan(noi_dung: str) -> None:
    # Gắn sự đồng ý với nội dung đã hiển thị trong lần mở này.
    st.session_state[KHOA_DONG_Y_AI_NGOAI] = noi_dung


@st.dialog("Điều khoản khi chuyển sang AI bên ngoài")
def hop_thoai_ai_ngoai() -> None:
    ban = doc_dieu_khoan_ai_ngoai()
    noi_dung = ban.get("noi_dung", "")
    nhan_quay_lai = "Quay lại Luật Gần Bản"
    if noi_dung:
        hien_thi_dieu_khoan_ai_ngoai(noi_dung, ban.get("dinh_dang"))
        nut_nghe_canh_bao(noi_dung, key="is20_nghe_canh_bao")
        st.caption("Luật Gần Bản chỉ mở liên kết. Câu hỏi và bản ghi âm không tự động gửi sang công cụ bên ngoài.")

        if st.session_state.get(KHOA_DONG_Y_AI_NGOAI) == noi_dung:
            st.link_button("Mở ChatGPT (OpenAI)", LINK_CHATGPT, use_container_width=True)
            st.link_button("Mở Gemini (Google)", LINK_GEMINI, use_container_width=True)
        else:
            st.caption("Tôi đã đọc và hiểu các nội dung cảnh báo trên và tự nguyện tiếp tục truy cập công cụ AI bên ngoài.")
            st.button(
                "Đồng ý",
                key="is20_chap_nhan",
                type="primary",
                use_container_width=True,
                on_click=_chap_nhan_dieu_khoan,
                args=(noi_dung,),
            )
            nhan_quay_lai = "Không đồng ý"
    else:
        st.warning("Hiện chưa mở được điều khoản. Bà con có thể quay lại và nhờ cán bộ hỗ trợ.")

    if st.button(nhan_quay_lai, key="is20_quay_lai", use_container_width=True):
        st.session_state.pop(KHOA_DONG_Y_AI_NGOAI, None)
        st.rerun()


def hien_thi_lua_chon_ai_ngoai() -> None:
    if st.button("🤖 Chuyển sang AI bên ngoài", key="is20_mo_canh_bao",
                 use_container_width=True):
        st.session_state.pop(KHOA_DONG_Y_AI_NGOAI, None)
        hop_thoai_ai_ngoai()


def nut_goi_can_bo(kq: dict) -> None:
    st.markdown("<br>", unsafe_allow_html=True)
    tt = kq.get("thu_tuc")
    ma_phien = hashlib.md5(
        f"{tt.key if tt else ''}_{kq.get('cau_noi', '')}".encode("utf-8")
    ).hexdigest()[:10]
    khoa_cb = f"da_goi_cb_{ma_phien}"

    if st.button("🙋 CẦN CÁN BỘ HỖ TRỢ TRỰC TIẾP", key=f"btn_cb_{ma_phien}", use_container_width=True):
        if not ss.get(khoa_cb):
            _ghi_phan_hoi_khong_dinh_danh("can_can_bo", kq)
            ss[khoa_cb] = True
            ss.danh_sach_yeu_cau.append({
                "thoi_gian": datetime.now().strftime("%d/%m %H:%M:%S"),
                "van_de": tt.ten if tt else kq["tuyen"]["ten_nhom"],
                "ma": tt.ma_thu_tuc if tt else "",
                "chi_tiet": kq["cau_noi"],
                "tin_cay": kq["tuyen"].get("tin_cay_thu_tuc", 0),
                "trang_thai": "Mới",
            })

    if ss.get(khoa_cb):
        st.success("✅ Đã ghi nhận yêu cầu hỗ trợ. Bấm nút xanh bên dưới để nhắn tin hoặc gửi ghi âm trực tiếp cho cán bộ:")

    st.link_button(
        "💬 Nhắn tin trực tiếp với cán bộ qua Messenger",
        LINK_MESSENGER,
        type="primary",
        use_container_width=True,
    )


def hien_ket_qua(kq: dict) -> None:
    if kq.get("loi"):
        st.error(kq["loi"])
        _loa_he_thong("sys_network_err", kq["loi"], nhan="Nghe lời nhắc", tu_phat=True)
        kq.setdefault("tuyen", {"ten_nhom": "VẤN ĐỀ KHÁC", "tin_cay_thu_tuc": 0})
        nut_goi_can_bo(kq)
        return
    if kq.get("canh_bao"):
        st.info(kq["canh_bao"])

    tuyen, tt = kq["tuyen"], kq.get("thu_tuc")

    if tuyen["can_can_bo"] or tt is None:
        cau_hoi = (tuyen.get("cau_hoi_lam_ro")
                   or "Bà con muốn hỏi về việc gì ạ? Bà con nói rõ hơn giúp máy nhé.")
        import html as _html
        st.markdown(
            f'<div style="font-size:22px;line-height:1.6;padding:14px 16px;'
            f'background:#FFF8E1;border-left:5px solid #F0A500;border-radius:8px;">'
            f'❓ {_html.escape(str(cau_hoi))}</div>',
            unsafe_allow_html=True,
        )
        la_ngoai_pv = bool(
            tuyen.get("ngoai_pham_vi")
            or (tt is None and not tuyen.get("cau_hoi_lam_ro"))
            or str(tuyen.get("ten_nhom") or "").upper() == "VẤN ĐỀ KHÁC"
        )
        if la_ngoai_pv:
            _loa_he_thong(
                "sys_out_of_scope",
                "Việc này chưa có trong hệ thống. Bà con bấm nút bên dưới để gặp cán bộ hỗ trợ trực tiếp.",
                nhan="Nghe lời nhắc ngoài phạm vi",
                tu_phat=True,
            )
        else:
            _loa_he_thong("sys_clarify", cau_hoi, nhan="Nghe câu hỏi", tu_phat=True)
        st.caption("Bà con bấm micro ở trên để nói lại, hoặc bấm nút dưới để gặp cán bộ.")
        nut_goi_can_bo(kq)
        return

    dg = kq["don_gian"]
    st.success(f"🏷️ **{tt.ten}**")
    chi_hien_da_duyet = _os.getenv("LGB_CHI_HIEN_DA_DUYET", "1") == "1"
    if dg.get("_da_duyet"):
        st.caption(f"✅ Nội dung đã được **{dg.get('_nguoi_duyet','cán bộ')}** duyệt.")
    elif chi_hien_da_duyet and not auth.nguoi_dang_nhap():
        st.warning(
            "Nội dung hướng dẫn cho thủ tục này đang chờ cán bộ tư pháp kiểm duyệt (nguyên tắc CT-01). "
            "Bà con vui lòng bấm nút bên dưới để được cán bộ hỗ trợ trực tiếp."
        )
        _loa_he_thong(
            "sys_pending",
            "Nội dung hướng dẫn cho thủ tục này đang chờ cán bộ tư pháp kiểm duyệt. Bà con vui lòng nhờ cán bộ hỗ trợ trực tiếp.",
            nhan="Nghe lời nhắc",
            tu_phat=True,
        )
        nut_goi_can_bo(kq)
        return
    else:
        st.info("⚠️ Bản xem trước dành cho cán bộ — nội dung này chưa được ký duyệt để phát cho người dân.")

    with st.container(border=True):
        st.markdown('<div class="the-tra-loi">', unsafe_allow_html=True)
        st.markdown(f"**{dg.get('tom_tat_1_cau','')}**")
        di = dg.get("di_dau", {})
        st.markdown(f"📍 **Đi đâu:** {di.get('noi_don_gian','—')}")
        bb = [m for m in dg.get("mang_gi", []) if m.get("bat_buoc")]
        kbb = [m for m in dg.get("mang_gi", []) if not m.get("bat_buoc")]
        if bb:
            st.markdown("🎒 **Mang theo:**")
            for m in bb:
                sl = f" — {m['so_luong']}" if m.get("so_luong") else ""
                st.markdown(f"  • {m['ten_don_gian']}{sl}")
        c1, c2 = st.columns(2)
        c1.markdown(f"⏱️ **Chờ:** {dg.get('bao_lau','—')}")
        c2.markdown(f"💰 **Tiền:** {dg.get('bao_nhieu_tien','—')}")
        st.markdown("</div>", unsafe_allow_html=True)

    ma_chon = kq.get("ma_ngon_ngu") or ("mong" if kq.get("la_tieng_mong", True) else "viet")
    cac_ma = list(kq.get("cac_ngon_ngu") or [ma_chon])
    if NN.MA_TIENG_VIET not in cac_ma:
        cac_ma.append(NN.MA_TIENG_VIET)

    def _ghi_chu(ma: str) -> str:
        if ma == "mong":
            tang_mong = kq.get("tang_tts", "")
            if tang_mong == "vi_phonetic":
                return "Giọng máy đọc tiếng dân tộc thiểu số."
            return NHAN_TANG.get(tang_mong, "") if tang_mong else ""
        if ma == "tay":
            tang_tay = kq.get("tang_tts_tay", "")
            return NHAN_TANG.get(tang_tay, "Giọng máy đọc tiếng dân tộc thiểu số.") if tang_tay else "Giọng máy đọc tiếng dân tộc thiểu số."
        if ma != NN.MA_TIENG_VIET:
            tang = kq.get(f"tang_tts_{ma}", "")
            return NHAN_TANG.get(tang, "") if tang else ""
        return ""

    cac_loa = []
    for ma in cac_ma:
        nn = NN.theo_ma(ma)
        duong_dan = kq.get(f"audio_{ma}", "")
        if ma != NN.MA_TIENG_VIET and not duong_dan:
            continue
        ten = nn.ten if nn else ma
        cac_loa.append((ma, duong_dan, f"Nghe bằng {ten[:1].lower()}{ten[1:]}",
                        _ghi_chu(ma)))

    co_tieng_chon = any(ma == ma_chon for ma, *_ in cac_loa)
    tieng_tu_phat = ma_chon if co_tieng_chon else "viet"

    for ma, duong_dan, nhan, ghi_chu in cac_loa:
        if ma == "viet" and not duong_dan:
            loa(kq.get("kich_ban", ""), nhan=nhan, tu_phat=(ma == tieng_tu_phat))
        else:
            nut_loa(duong_dan, nhan=nhan, tu_phat=(ma == tieng_tu_phat))
        if ghi_chu:
            st.caption(ghi_chu)

    if ma_chon in ("mong", "dao"):
        _loa_he_thong(
            "sys_replay",
            "Bà con bấm nút loa để nghe lại.",
            nhan="Nghe lại hướng dẫn",
            tu_phat=False,
        )

    if kq.get("tay"):
        with st.expander("📖 Xem chữ tiếng Tày"):
            st.caption("chữ Tày–Nùng hệ Latinh · bản dịch máy, chưa được duyệt")
            st.markdown(f"### {kq['tay']}")

    if kq.get("mong"):
        with st.expander("📖 Xem chữ tiếng Mông"):
            nhan_ortho = ("chữ Mông kiểu Việt Nam" if HMONG_ORTHOGRAPHY == "vn"
                          else "chữ Mông RPA")
            st.caption(nhan_ortho)
            st.markdown(f"### {kq['mong']['hien_thi']}")
            st.text(f"RPA        : {kq['mong']['rpa']}")
            st.text(f"Phiên âm VN: {kq['mong']['vn']}")

    for ma, noi_dung_dich in (kq.get("ban_dich") or {}).items():
        if not noi_dung_dich:
            continue
        nn = NN.theo_ma(ma)
        ten_hien = nn.ten if nn else ma
        chu_thich = (CAU_HINH_DICH_CHUNG.get(ma) or {}).get("chu_thich", "bản dịch máy")
        with st.expander(f"📖 Xem chữ {ten_hien.lower()}"):
            st.caption(chu_thich)
            st.markdown(f"### {noi_dung_dich}")

    la_can_bo = bool(auth.nguoi_dang_nhap())

    with st.expander("⚖️ Căn cứ pháp lý & đối chiếu tài liệu gốc"):
        st.caption(f"Mã thủ tục {tt.ma_thu_tuc} · cấp {tt.cap_thuc_hien}")
        if la_can_bo:
            cot1, cot2 = st.columns(2)
            cot1.metric("Độ tin cậy bản tóm tắt", f"{dg.get('do_tin_cay', 0):.0%}")
            cot2.metric("Độ tin cậy phân loại", f"{tuyen.get('tin_cay_thu_tuc', 0):.0%}")
            if kq.get("tang_tts"):
                st.caption(f"Giọng Mông đã dùng: {NHAN_TANG.get(kq.get('tang_tts',''), '—')}")
            if kq.get("_loi_mong"):
                st.caption(f"Lỗi tiếng Mông: {kq['_loi_mong'][:200]}")
            if kq.get("tang_tts_dao"):
                st.caption(f"Giọng Dao đã dùng: {NHAN_TANG.get(kq['tang_tts_dao'], '—')}")
            if kq.get("tang_tts_tay"):
                st.caption(f"Giọng Tày đã dùng: {NHAN_TANG.get(kq['tang_tts_tay'], '—')}"
                           + (f" · dịch bằng {kq['model_dich_tay']}"
                              if kq.get("model_dich_tay") else ""))
            if kq.get("_loi_tay"):
                st.caption(f"Lỗi tiếng Tày: {kq['_loi_tay'][:200]}")
        if dg.get("chua_ro"):
            st.warning("Tài liệu **không nêu rõ**: " + "; ".join(dg["chua_ro"]))
            _loa_he_thong(
                "sys_unclear_law",
                "Tài liệu gốc chưa nêu rõ điểm này. Bà con hỏi thêm cán bộ xã nhé.",
                nhan="Nghe lưu ý chưa rõ",
                tu_phat=False,
            )
        for l in dg.get("luu_y", []):
            st.markdown(f"- {l}")
        if dg.get("cac_buoc"):
            st.markdown("**Các bước:**")
            for i, b in enumerate(dg["cac_buoc"], 1):
                st.markdown(f"{i}. {b}")
        if dg.get("trich_dan"):
            st.markdown("**Trích nguyên văn tài liệu gốc:**")
            for q in dg["trich_dan"]:
                st.markdown(f"> {q}")
        if kbb:
            st.markdown("**Giấy tờ không bắt buộc:** "
                        + ", ".join(m["ten_don_gian"] for m in kbb))
        if tt.pdf_path.exists():
            st.download_button("⬇️ Tải file hướng dẫn gốc (PDF)",
                               tt.pdf_path.read_bytes(),
                               file_name=f"{tt.ma_thu_tuc}.pdf", mime="application/pdf")
        if la_can_bo:
            tg = kq.get("thoi_gian", {})
            st.caption("Thời gian xử lý: "
                       + "  ·  ".join(f"{k} {v:.1f}s" for k, v in tg.items()))

    if ma_chon in ("mong", "dao"):
        st.caption("ℹ️ Thông tin mang tính hướng dẫn tham khảo. Khi nộp hồ sơ, bà con kiểm tra lại với cán bộ xã.")
        _loa_he_thong(
            "sys_disclaimer",
            "Thông tin mang tính hướng dẫn tham khảo. Bà con kiểm tra lại với cán bộ xã khi nộp hồ sơ.",
            nhan="Nghe lưu ý tham khảo",
            tu_phat=False,
        )

    khung_danh_gia_cau_tra_loi(kq)
    nut_goi_can_bo(kq)


if ss.ket_qua:
    st.write("---")
    hien_ket_qua(ss.ket_qua)
    hien_thi_lua_chon_ai_ngoai()


# ==========================================================================
# 4. ĐƯỜNG PHỤ — gõ chữ / chọn danh sách (TÍCH HỢP HỘP CHỌN DROPDOWN THẢ XUỐNG)
# ==========================================================================
st.markdown('<div class="lgb-phu">', unsafe_allow_html=True)
st.markdown("<br>", unsafe_allow_html=True)

with st.expander("⌨️ Không nói được? Gõ chữ hoặc chọn từ danh sách"):
    t_go, t_chon = st.tabs(["Gõ câu hỏi", "Chọn thủ tục"])

    with t_go:
        with st.form("form_go", clear_on_submit=False):
            txt = st.text_area(
                "Bà con cần hỏi việc gì?",
                placeholder="Ví dụ: Vợ tôi mới sinh con, tôi muốn làm giấy khai sinh",
                height=90)
            if st.form_submit_button("Gửi câu hỏi", type="primary",
                                      use_container_width=True) and txt.strip():
                xu_ly_cau_noi(txt.strip())
                st.rerun()

    with t_chon:
        st.caption("Chọn trực tiếp — trả lời ngay, dùng khi phòng ồn hoặc mạng yếu.")

        if lay_danh_sach_thu_tuc_cho_nguoi_dan:
            tu_khoa_db = st.text_input("🔍 Gõ từ khóa để lọc danh sách (nếu cần):", "", key="tim_db_cong_dan")
            ds_db = lay_danh_sach_thu_tuc_cho_nguoi_dan(tu_khoa_db.strip())
            if ds_db:
                st.success(f"Tìm thấy **{len(ds_db)}** thủ tục đã phê duyệt:")
                dict_db = {f"📌 {item['ten_thu_tuc']} (Mã: {item['ma_thu_tuc']})": item['ten_thu_tuc'] for item in ds_db}

                thu_tuc_duoc_chon = st.selectbox(
                    "👇 Bấm vào ô này để chọn thủ tục cần làm:",
                    options=list(dict_db.keys()),
                    key="sb_db_cong_dan"
                )

                if st.button("🚀 Xem hướng dẫn thủ tục đã chọn", type="primary", use_container_width=True):
                    ten_goc = dict_db[thu_tuc_duoc_chon]
                    xu_ly_cau_noi(ten_goc)
                    st.rerun()
            else:
                st.info("Chưa có thủ tục phù hợp nào được phê duyệt.")
            st.divider()

        nhom_chon = st.selectbox("Việc gì?", list(DANH_MUC_THU_TUC.keys()),
                                 format_func=lambda k: DANH_MUC_THU_TUC[k])
        ds = kb.theo_nhom(nhom_chon)
        if not ds:
            st.warning("Chưa có dữ liệu cho nhóm này.")
        else:
            tt_chon = st.selectbox("Thủ tục cụ thể", ds, format_func=lambda t: t.ten)
            if st.button("Xem hướng dẫn", type="primary", use_container_width=True):
                xu_ly_cau_noi(tt_chon.ten)
                st.rerun()

st.markdown('</div>', unsafe_allow_html=True)

# ==========================================================================
# 5. THANH BÊN — chỉ dành cho cán bộ
# ==========================================================================
if auth.nguoi_dang_nhap():
    with st.sidebar:
        st.divider()
        st.markdown("### Trạng thái hệ thống")
        tk = kb.thong_ke()
        st.metric("Thủ tục trong kho", tk["so_thu_tuc"])
        st.caption(f"Nhóm có dữ liệu: {tk['so_nhom']}  ·  "
                   f"{tk['tong_ky_tu']:,} ký tự văn bản gốc")
        st.caption(f"Giọng Mông: `{TTS_HMONG_PROVIDER}`  ·  "
                   f"Ngưỡng tin cậy: {NGUONG_TU_TIN:.0%}")
        if tk["thieu_pdf"]:
            st.error(f"Thiếu PDF: {', '.join(tk['thieu_pdf'][:5])}")
        if ss.danh_sach_yeu_cau:
            st.markdown("### Phiếu chờ cán bộ")
            for p in reversed(ss.danh_sach_yeu_cau[-5:]):
                st.caption(f"{p['thoi_gian']} — {p['van_de']}")
