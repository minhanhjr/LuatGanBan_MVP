# -*- coding: utf-8 -*-
"""Trình bày nội dung giới thiệu và điều khoản trên mọi cỡ màn hình."""
from __future__ import annotations

from html import escape, unescape
import json
import re

import streamlit as st

from core import auth
from core.config import DATA

_THE_NGUY_HIEM_CO_NOI_DUNG = (
    "script", "style", "iframe", "object", "embed", "applet",
    "svg", "math", "noscript", "template", "form", "textarea", "select",
)
_THE_NGUY_HIEM_DON = _THE_NGUY_HIEM_CO_NOI_DUNG + (
    "input", "button", "meta", "link", "base", "frame", "frameset",
)
_RE_THE_CO_NOI_DUNG = re.compile(
    r"<\s*(?:" + "|".join(_THE_NGUY_HIEM_CO_NOI_DUNG) + r")\b[^>]*>.*?<\s*/\s*(?:"
    + "|".join(_THE_NGUY_HIEM_CO_NOI_DUNG) + r")\s*>",
    re.IGNORECASE | re.DOTALL,
)
_RE_THE_DON = re.compile(
    r"<\s*/?\s*(?:" + "|".join(_THE_NGUY_HIEM_DON) + r")\b[^>]*>",
    re.IGNORECASE | re.DOTALL,
)
_RE_BINH_LUAN_HTML = re.compile(r"<!--.*?-->", re.DOTALL)
_RE_THE_HTML = re.compile(r"<([a-zA-Z][a-zA-Z0-9:-]*)(\s+[^>]*?)?(\s*/?)>", re.DOTALL)
_RE_THUOC_TINH = re.compile(
    r"""([a-zA-Z_:][a-zA-Z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?""",
    re.DOTALL,
)
_THUOC_TINH_URL = {"href", "src", "action", "poster", "background", "cite", "data"}
_THUOC_TINH_CAM = {"srcdoc", "formaction", "xlink:href"}
_RE_DATA_ANH_AN_TOAN = re.compile(
    r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_RE_CSS_NGUY_HIEM = re.compile(
    r"(?:expression\s*\(|javascript\s*:|vbscript\s*:|url\s*\(|@import|behavior\s*:|-moz-binding)",
    re.IGNORECASE,
)


def _url_an_toan(ten_attr: str, gia_tri: str) -> bool:
    sach = re.sub(r"[\x00-\x20]+", "", unescape(gia_tri or ""))
    if not sach:
        return False
    thap = sach.lower()
    if thap.startswith(("https://", "http://", "mailto:", "tel:", "#")):
        return True
    if sach.startswith("/") and not sach.startswith("//"):
        return True
    if ten_attr == "src" and _RE_DATA_ANH_AN_TOAN.match(sach):
        return True
    return False


def _loc_thuoc_tinh_the(match: re.Match) -> str:
    ten_the = match.group(1)
    phan_attr = match.group(2) or ""
    tu_dong = match.group(3) or ""
    if not phan_attr.strip():
        return f"<{ten_the}{tu_dong}>"

    giu_lai: list[str] = []
    for am in _RE_THUOC_TINH.finditer(phan_attr):
        k = am.group(1)
        k_low = k.lower()
        if k_low.startswith("on") or k_low in _THUOC_TINH_CAM:
            continue
        val = am.group(2)
        if val is None:
            val = am.group(3)
        if val is None:
            val = am.group(4)

        if k_low in _THUOC_TINH_URL:
            if val is None or not _url_an_toan(k_low, val):
                continue
        elif k_low == "style":
            if val is None or _RE_CSS_NGUY_HIEM.search(unescape(val)):
                continue

        if val is None:
            giu_lai.append(k)
        else:
            giu_lai.append(f'{k}="{escape(unescape(val), quote=True)}"')

    attr_str = (" " + " ".join(giu_lai)) if giu_lai else ""
    return f"<{ten_the}{attr_str}{tu_dong}>"


def loc_html_an_toan(noi_dung: str) -> str:
    """Loại bỏ thẻ/thuộc tính thực thi mã (XSS) nhưng giữ nguyên định dạng văn bản & Markdown."""
    if not noi_dung:
        return ""
    s = str(noi_dung)
    for _ in range(5):
        truoc = s
        s = _RE_BINH_LUAN_HTML.sub("", s)
        s = _RE_THE_CO_NOI_DUNG.sub("", s)
        s = _RE_THE_DON.sub("", s)
        if s == truoc:
            break
    return _RE_THE_HTML.sub(_loc_thuoc_tinh_the, s)


# Lưu trên volume Docker hiện có, ngoài các thư mục có nút xóa cache.
TEP_DIEU_KHOAN_AI_NGOAI = DATA / "cache" / "cau_hinh" / "dieu_khoan_ai_ngoai.json"


def tai_khoan_sua_dieu_khoan_ai() -> dict | None:
    dang_nhap = auth.nguoi_dang_nhap()
    if not dang_nhap:
        return None
    # Dùng vai trò hiện tại, kể cả khi tài khoản đã mở phiên trước khi đổi quyền.
    tai_khoan = auth.doc_users().get(dang_nhap.get("ten_dang_nhap"))
    if tai_khoan and tai_khoan.get("kich_hoat", True) and tai_khoan.get("vai_tro") in ("admin", "can_bo"):
        return tai_khoan
    return None


def co_quyen_dang_dieu_khoan_ai_ngoai() -> bool:
    return tai_khoan_sua_dieu_khoan_ai() is not None


def doc_dieu_khoan_ai_ngoai() -> dict:
    try:
        ban = json.loads(TEP_DIEU_KHOAN_AI_NGOAI.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    if isinstance(ban, dict) and isinstance(ban.get("noi_dung"), str) and ban["noi_dung"].strip():
        return ban
    return {}


def doc_tep_van_ban(tep) -> str:
    from core.van_ban_word import docx_sang_html

    data = tep.getvalue()
    if tep.name.lower().endswith(".docx"):
        try:
            return docx_sang_html(data)
        except Exception:
            st.error("Không đọc được tài liệu Word. Hãy kiểm tra tệp .docx.")
            return ""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _hien_word(noi_dung: str) -> None:
    st.html("""
      <style>
      .lgb-word {background:white; color:#171717; padding:clamp(12px,3vw,32px);
        width:100%; min-width:0; max-width:100%; box-sizing:border-box; overflow-x:auto;
        font-family:'Times New Roman',serif; line-height:1.4; overflow-wrap:anywhere;}
      .lgb-word p {margin:0; white-space:pre-wrap;}
      .lgb-word :is(h1,h2,h3,h4,h5,h6) {margin:0; color:inherit;}
      .lgb-word img {max-width:100%; height:auto;}
      .lgb-word table {width:100%; border-collapse:collapse; table-layout:fixed;}
      .lgb-word td, .lgb-word th {border:1px solid #ccc; padding:4px 6px;
        vertical-align:top; white-space:normal; overflow-wrap:anywhere;}
      .lgb-word ul, .lgb-word ol {padding-left:1.5em;}
      </style>
      """)
    st.html(loc_html_an_toan(noi_dung))


def hien_thi_dieu_khoan_ai_ngoai(noi_dung: str, dinh_dang=None, *, key="is20_cong_dan") -> None:
    dinh_dang = dinh_dang or {}
    if dinh_dang.get("word"):
        with st.container(height=300, border=True):
            _hien_word(dinh_dang["word"])
    elif dinh_dang.get("pdf"):
        import base64
        import io
        import pdfplumber
        data = base64.b64decode(dinh_dang["pdf"])
        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                so = st.selectbox("Trang PDF", range(1, len(pdf.pages) + 1), key=key+"_trang")
                page = pdf.pages[so - 1]
                anh = page.to_image(resolution=min(150, 72 * 1400 / max(page.width, page.height)))
                st.image(anh.original, use_container_width=True)
        except Exception:
            st.text(noi_dung)
        st.download_button("Tải bản PDF gốc", data, file_name="dieu-khoan.pdf",
                           mime="application/pdf", key=key+"_tai_pdf")
    else:
        with st.container(height=245, border=True):
            st.html(f'<div style="white-space: pre-wrap; overflow-wrap: anywhere;">{escape(noi_dung)}</div>')


def hien_thi_van_ban(noi_dung: str, *, key: str) -> None:
    """Hiển thị cả Markdown và HTML, đồng thời giới hạn kiểu trong khung văn bản."""
    if key.removesuffix("-preview") not in {"lgb-van-ban-gioi-thieu", "lgb-van-ban-dieu-khoan"}:
        raise ValueError("Khóa khung văn bản không hợp lệ")

    if noi_dung.startswith('<article class="lgb-word">'):
        with st.container(key=key+"-word"):
            _hien_word(noi_dung)
        return

    css = """
    <style>
      .st-key-lgb-van-ban-gioi-thieu, .st-key-lgb-van-ban-dieu-khoan {
        background: #fff; color: #111; padding: clamp(15px, 3.5vw, 45px);
        margin: 5px auto; max-width: 900px; width: 100%; box-sizing: border-box;
        border-radius: 6px; box-shadow: 0 4px 20px rgba(0, 0, 0, 0.08);
        font-family: 'Times New Roman', Times, serif; line-height: 1.7;
        font-size: clamp(15px, 1.8vw, 17px); overflow-wrap: anywhere;
      }
      .st-key-lgb-van-ban-gioi-thieu img, .st-key-lgb-van-ban-dieu-khoan img {
        max-width: 100% !important; height: auto !important; display: block !important;
        margin: 20px auto !important; border-radius: 6px !important;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.12) !important;
      }
      .st-key-lgb-van-ban-gioi-thieu h2, .st-key-lgb-van-ban-gioi-thieu h3,
      .st-key-lgb-van-ban-gioi-thieu h4, .st-key-lgb-van-ban-dieu-khoan h2,
      .st-key-lgb-van-ban-dieu-khoan h3, .st-key-lgb-van-ban-dieu-khoan h4 {
        color: #003366 !important; font-family: 'Times New Roman', Times, serif !important;
        font-weight: bold !important; margin-top: 20px !important; margin-bottom: 10px !important;
        overflow-wrap: anywhere;
      }
      .st-key-lgb-van-ban-gioi-thieu p, .st-key-lgb-van-ban-gioi-thieu li,
      .st-key-lgb-van-ban-dieu-khoan p, .st-key-lgb-van-ban-dieu-khoan li {
        margin-bottom: 12px !important; overflow-wrap: anywhere;
      }
      .st-key-lgb-van-ban-gioi-thieu table, .st-key-lgb-van-ban-dieu-khoan table {
        border-collapse: collapse; width: 100%; margin: 15px 0; display: block;
        overflow-x: auto; white-space: normal;
      }
      .st-key-lgb-van-ban-gioi-thieu th, .st-key-lgb-van-ban-gioi-thieu td,
      .st-key-lgb-van-ban-dieu-khoan th, .st-key-lgb-van-ban-dieu-khoan td {
        border: 1px solid #ccc; padding: 8px 12px; text-align: left;
      }
    </style>
    """
    if key.endswith("-preview"):
        css = css.replace(".st-key-"+key.removesuffix("-preview"), ".st-key-"+key)
    st.html(css)
    with st.container(key=key):
        st.markdown(loc_html_an_toan(noi_dung), unsafe_allow_html=True)

