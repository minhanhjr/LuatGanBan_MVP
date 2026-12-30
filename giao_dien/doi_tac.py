# -*- coding: utf-8 -*-
"""Dải logo Đối tác & Đơn vị bảo trợ chạy ngang cho Luật Gần Bản.

- Đọc ảnh logo từ thư mục `assets/partners/` (hỗ trợ .png, .svg, .jpg, .webp).
- Nếu thiếu file ảnh của đơn vị nào, tự hiển thị huy hiệu chữ gọn đẹp để không vỡ hình.
- Khi cần thêm công ty/đối tác mới, chỉ cần thêm 1 mục vào `DANH_SACH_DOI_TAC`
  và chép file logo tương ứng vào `assets/partners/`.
"""
from __future__ import annotations

import base64
from html import escape
from pathlib import Path
from typing import Any

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
THU_MUC_LOGO = ROOT / "assets" / "partners"

MIME_THEO_DUOI = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}

DANH_SACH_DOI_TAC: list[dict[str, Any]] = [
    {
        "ma": "tallaw",
        "ten": "TAL Law",
        "vai_tro": "Đơn vị bảo trợ pháp lý",
        "url": "https://tallaw.vn",
        "logo": "tallaw.png",
        "nhan_du_phong": "TAL LAW",
        "mau": "#113124",
        "max_h": 44,
    },
    {
        "ma": "undp",
        "ten": "UNDP Việt Nam",
        "vai_tro": "Chương trình Phát triển LHQ",
        "url": "https://www.undp.org/vi/vietnam",
        "logo": "undp.svg",
        "nhan_du_phong": "UNDP",
        "mau": "#0468b1",
        "max_h": 60,
    },
    {
        "ma": "nic",
        "ten": "NIC",
        "vai_tro": "Đổi mới sáng tạo Quốc gia",
        "url": "https://nic.gov.vn/",
        "logo": "nic.png",
        "nhan_du_phong": "NIC",
        "mau": "#1d3b8b",
        "max_h": 48,
    },
    {
        "ma": "samsung",
        "ten": "Samsung",
        "vai_tro": "Đối tác đồng hành RE:ACT",
        "url": "https://www.samsung.com/vn/",
        "logo": "samsung.png",
        "nhan_du_phong": "SAMSUNG",
        "mau": "#1428a0",
        "max_h": 30,
    },
    {
        "ma": "react",
        "ten": "RE:ACT",
        "vai_tro": "Living Lab 2026",
        "url": "https://www.undp.org/vi/vietnam/press-releases/undp-nic-va-samsung-khoi-dong-thu-thach-thanh-nien-doi-moi-sang-tao-vi-cong-dong-ben-vung",
        "logo": "react.png",
        "nhan_du_phong": "RE:ACT",
        "mau": "#1d4ed8",
        "max_h": 50,
    },
    {
        "ma": "bambuup",
        "ten": "BambuUP",
        "vai_tro": "Kết nối Đổi mới sáng tạo",
        "url": "https://bambuup.com/",
        "logo": "bambuup.png",
        "nhan_du_phong": "BambuUP",
        "mau": "#14b8a6",
        "max_h": 58,
    },
    {
        "ma": "apag",
        "ten": "ĐH Hành chính & Chính sách công",
        "vai_tro": "Đơn vị đồng hành",
        "url": "https://apag.edu.vn/",
        "logo": "apag.png",
        "nhan_du_phong": "APAG",
        "mau": "#1e3a8a",
        "max_h": 42,
    },
]


@st.cache_data(show_spinner=False)
def _doc_logo_data_uri(ten_tep: str) -> str:
    """Đọc ảnh logo từ assets/partners và trả về data URI (base64)."""
    if not ten_tep:
        return ""
    p = THU_MUC_LOGO / ten_tep
    if not p.is_file():
        return ""
    mime = MIME_THEO_DUOI.get(p.suffix.lower())
    if not mime:
        return ""
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _tao_the_doi_tac(dt: dict[str, Any]) -> str:
    ten = escape(str(dt["ten"]))
    vai_tro = escape(str(dt.get("vai_tro", "")))
    url = escape(str(dt["url"]), quote=True)
    nhan = escape(str(dt.get("nhan_du_phong", dt["ten"])))
    mau = escape(str(dt.get("mau", "#003366")), quote=True)
    max_h = int(dt.get("max_h", 48))

    data_uri = _doc_logo_data_uri(str(dt.get("logo", "")))
    if data_uri:
        hinh = (
            f'<img src="{data_uri}" alt="{ten}" class="lgb-dt-logo" '
            f'style="max-height:{max_h}px;" loading="lazy">'
        )
    else:
        hinh = (
            f'<div class="lgb-dt-badge" style="color:{mau};border-color:{mau}33;'
            f'background:{mau}0f;">{nhan}</div>'
        )

    phu_de = f'<div class="lgb-dt-sub">{vai_tro}</div>' if vai_tro else ""
    return (
        f'<a class="lgb-dt-card" href="{url}" target="_blank" '
        f'rel="noopener noreferrer" title="{ten}">'
        f'<span class="lgb-dt-bar" style="background:{mau};"></span>'
        f'<div class="lgb-dt-visual">{hinh}</div>'
        f'<div class="lgb-dt-meta">'
        f'<div class="lgb-dt-name">{ten}</div>'
        f"{phu_de}"
        f"</div>"
        f"</a>"
    )


def hien_thi_doi_tac_bao_tro(
    tieu_de: str = "Đối tác & Đơn vị bảo trợ",
    hien_apag: bool = True,
    toc_do_giay: int = 30,
) -> None:
    """Hiển thị dải logo đối tác & đơn vị bảo trợ chạy ngang tự động, dừng khi rê chuột."""
    danh_sach = [
        dt for dt in DANH_SACH_DOI_TAC
        if hien_apag or dt.get("ma") != "apag"
    ]
    if not danh_sach:
        return

    mot_vong = "".join(_tao_the_doi_tac(dt) for dt in danh_sach)
    # Nhân đôi dãy thẻ để hiệu ứng translateX(-50%) chạy vòng lặp liền mạch
    day_the = mot_vong + mot_vong
    tieu_de_an_toan = escape(tieu_de)

    st.html(f"""
    <style>
      .lgb-dt-wrap {{
        background: linear-gradient(180deg, #f8fafc 0%, #ffffff 100%);
        border: 1px solid #e2e8f0;
        border-radius: 18px;
        margin: 2rem 0 0.6rem;
        padding: 1.6rem 1rem 1.15rem;
        text-align: center;
        box-shadow: 0 2px 12px rgba(15, 23, 42, 0.03);
      }}
      .lgb-dt-title {{
        color: #0f294a;
        font-size: 1.25rem;
        font-weight: 800;
        letter-spacing: -0.01em;
        margin: 0 0 10px;
        padding: 0;
      }}
      .lgb-dt-arrow {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 30px;
        height: 30px;
        border-radius: 50%;
        background: #ffffff;
        border: 1px solid #e2e8f0;
        color: #475569;
        font-size: 14px;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.05);
        margin-bottom: 16px;
      }}
      .lgb-dt-viewport {{
        overflow: hidden;
        width: 100%;
        padding: 8px 0 16px;
        -webkit-mask-image: linear-gradient(to right, transparent, #000 6%, #000 94%, transparent);
        mask-image: linear-gradient(to right, transparent, #000 6%, #000 94%, transparent);
      }}
      .lgb-dt-track {{
        display: flex;
        align-items: stretch;
        gap: 16px;
        width: max-content;
        animation: lgb-dt-scroll {int(toc_do_giay)}s linear infinite;
      }}
      .lgb-dt-viewport:hover .lgb-dt-track {{
        animation-play-state: paused;
      }}
      .lgb-dt-card {{
        position: relative;
        overflow: hidden;
        flex: 0 0 192px;
        min-height: 144px;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: space-between;
        padding: 18px 14px 14px;
        background: #ffffff;
        border: 1px solid #e8eef5;
        border-radius: 16px;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05), 0 1px 3px rgba(15, 23, 42, 0.03);
        text-decoration: none !important;
        transition: transform 0.25s cubic-bezier(0.22, 1, 0.36, 1),
                    box-shadow 0.25s ease,
                    border-color 0.25s ease;
      }}
      .lgb-dt-bar {{
        position: absolute;
        top: 0;
        left: 0;
        right: 0;
        height: 3px;
        opacity: 0.28;
        transition: opacity 0.25s ease;
      }}
      .lgb-dt-card:hover {{
        transform: translateY(-4px);
        box-shadow: 0 12px 26px rgba(15, 23, 42, 0.10), 0 2px 6px rgba(15, 23, 42, 0.04);
        border-color: #cbd5e1;
      }}
      .lgb-dt-card:hover .lgb-dt-bar {{
        opacity: 1;
      }}
      .lgb-dt-visual {{
        width: 100%;
        height: 66px;
        display: flex;
        align-items: center;
        justify-content: center;
        margin-bottom: 10px;
      }}
      .lgb-dt-logo {{
        max-width: 152px;
        max-height: 58px;
        width: auto;
        height: auto;
        object-fit: contain;
        border-radius: 6px;
        image-rendering: -webkit-optimize-contrast;
        transition: transform 0.25s ease;
      }}
      .lgb-dt-card:hover .lgb-dt-logo {{
        transform: scale(1.04);
      }}
      .lgb-dt-badge {{
        padding: 8px 14px;
        border-radius: 8px;
        border: 1px solid;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
        font-weight: 800;
        font-size: 0.92rem;
        letter-spacing: 0.04em;
      }}
      .lgb-dt-meta {{
        width: 100%;
        display: flex;
        flex-direction: column;
        align-items: center;
      }}
      .lgb-dt-name {{
        font-size: 0.86rem;
        font-weight: 700;
        color: #1e293b;
        line-height: 1.25;
        text-align: center;
      }}
      .lgb-dt-sub {{
        font-size: 0.72rem;
        color: #64748b;
        margin-top: 3px;
        line-height: 1.25;
        text-align: center;
      }}
      .lgb-dt-dots {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        margin-top: 2px;
      }}
      .lgb-dt-dot-active {{
        width: 20px;
        height: 5px;
        border-radius: 999px;
        background: #dc2626;
      }}
      .lgb-dt-dot {{
        width: 5px;
        height: 5px;
        border-radius: 999px;
        background: #cbd5e1;
      }}
      @keyframes lgb-dt-scroll {{
        0% {{ transform: translateX(0); }}
        100% {{ transform: translateX(-50%); }}
      }}
      @media (prefers-reduced-motion: reduce) {{
        .lgb-dt-track {{
          animation: none;
          flex-wrap: wrap;
          justify-content: center;
          width: 100%;
        }}
      }}
      @media (max-width: 640px) {{
        .lgb-dt-wrap {{
          padding: 1.25rem 0.65rem 1rem;
          border-radius: 14px;
        }}
        .lgb-dt-card {{
          flex: 0 0 160px;
          min-height: 132px;
          padding: 14px 10px 12px;
        }}
        .lgb-dt-logo {{
          max-width: 132px;
        }}
      }}
    </style>
    <section class="lgb-dt-wrap notranslate" translate="no" aria-label="{tieu_de_an_toan}">
      <h2 class="lgb-dt-title">{tieu_de_an_toan}</h2>
      <div class="lgb-dt-arrow" aria-hidden="true">&#8594;</div>
      <div class="lgb-dt-viewport">
        <div class="lgb-dt-track">{day_the}</div>
      </div>
      <div class="lgb-dt-dots" aria-hidden="true">
        <span class="lgb-dt-dot-active"></span>
        <span class="lgb-dt-dot"></span>
        <span class="lgb-dt-dot"></span>
      </div>
    </section>
    """)
