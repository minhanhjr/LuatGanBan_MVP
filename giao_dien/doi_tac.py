# -*- coding: utf-8 -*-
"""Dải logo Đối tác & Đơn vị bảo trợ dạng thanh cuộn ngang có nút mũi tên chuyển trang.

- Đọc ảnh logo từ thư mục `assets/partners/` (hỗ trợ .png, .svg, .jpg, .webp).
- Hiển thị đúng 1 hàng ngang duy nhất (không lặp, không xuống dòng), hỗ trợ:
  + Bấm nút mũi tên ← / → để trượt sang các đơn vị còn lại.
  + Kéo/cuộn ngang mượt bằng chuột hoặc vuốt tay trên điện thoại.
  + Bấm chấm phân trang bên dưới để nhảy nhanh.
  + Tự động chuyển mượt mỗi 4 giây (tự dừng khi rê chuột vào).
- Khi cần thêm công ty/đối tác mới, chỉ cần thêm 1 mục vào `DANH_SACH_DOI_TAC`
  và chép file logo tương ứng vào `assets/partners/`.
"""
from __future__ import annotations

import base64
from html import escape
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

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


@st.cache_data(show_spinner=False)
def _tao_html_doi_tac(tieu_de: str, hien_apag: bool, tu_dong_giay: float) -> str:
    """Dựng và lưu cache HTML dải logo đối tác để tránh dựng lại mỗi lần Streamlit rerun."""
    danh_sach = [
        dt for dt in DANH_SACH_DOI_TAC
        if hien_apag or dt.get("ma") != "apag"
    ]
    if not danh_sach:
        return ""

    day_the = "".join(_tao_the_doi_tac(dt) for dt in danh_sach)
    tieu_de_an_toan = escape(tieu_de)
    auto_ms = max(0, int(float(tu_dong_giay) * 1000))

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<style>
  * {{
    box-sizing: border-box;
  }}
  html, body {{
    margin: 0;
    padding: 0;
    background: transparent;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    overflow: hidden;
  }}
  .lgb-dt-wrap {{
    background: linear-gradient(180deg, #f8fafc 0%, #ffffff 100%);
    border: 1px solid #e2e8f0;
    border-radius: 18px;
    padding: 20px 18px 16px;
    text-align: center;
    box-shadow: 0 2px 12px rgba(15, 23, 42, 0.03);
    user-select: none;
  }}
  .lgb-dt-title {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    color: #0f294a;
    font-size: 21px;
    font-weight: 700;
    letter-spacing: -0.01em;
    margin: 0 0 10px;
    padding: 0;
  }}
  .lgb-dt-controls {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    margin-bottom: 14px;
  }}
  .lgb-dt-btn {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 34px;
    height: 34px;
    border-radius: 50%;
    background: #ffffff;
    border: 1px solid #dbe2ea;
    color: #334155;
    font-size: 16px;
    line-height: 1;
    cursor: pointer;
    box-shadow: 0 2px 6px rgba(15, 23, 42, 0.06);
    transition: all 0.2s ease;
    padding: 0;
  }}
  .lgb-dt-btn:hover {{
    background: #0f294a;
    border-color: #0f294a;
    color: #ffffff;
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(15, 41, 74, 0.20);
  }}
  .lgb-dt-btn:active {{
    transform: scale(0.95);
  }}
  .lgb-dt-stage {{
    position: relative;
    width: 100%;
  }}
  .lgb-dt-viewport {{
    display: flex;
    flex-wrap: nowrap;
    align-items: stretch;
    gap: 16px;
    overflow-x: auto;
    overflow-y: hidden;
    scroll-behavior: smooth;
    scroll-snap-type: x proximity;
    padding: 6px 4px 14px;
    scrollbar-width: none;
    -ms-overflow-style: none;
    -webkit-overflow-scrolling: touch;
  }}
  .lgb-dt-viewport::-webkit-scrollbar {{
    display: none;
  }}
  .lgb-dt-card {{
    position: relative;
    overflow: hidden;
    flex: 0 0 188px;
    min-height: 146px;
    scroll-snap-align: start;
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
    opacity: 0.32;
    transition: opacity 0.25s ease;
  }}
  .lgb-dt-card:hover {{
    transform: translateY(-4px);
    box-shadow: 0 12px 24px rgba(15, 23, 42, 0.10), 0 2px 6px rgba(15, 23, 42, 0.04);
    border-color: #cbd5e1;
  }}
  .lgb-dt-card:hover .lgb-dt-bar {{
    opacity: 1;
  }}
  .lgb-dt-visual {{
    width: 100%;
    height: 64px;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 10px;
  }}
  .lgb-dt-logo {{
    max-width: 150px;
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
    font-weight: 800;
    font-size: 14px;
    letter-spacing: 0.04em;
  }}
  .lgb-dt-meta {{
    width: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
  }}
  .lgb-dt-name {{
    font-size: 13.5px;
    font-weight: 700;
    color: #1e293b;
    line-height: 1.25;
    text-align: center;
  }}
  .lgb-dt-sub {{
    font-size: 11.5px;
    color: #64748b;
    margin-top: 3px;
    line-height: 1.25;
    text-align: center;
  }}
  .lgb-dt-dots {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    margin-top: 2px;
    min-height: 12px;
  }}
  .lgb-dt-dot {{
    width: 6px;
    height: 6px;
    border: none;
    padding: 0;
    border-radius: 999px;
    background: #cbd5e1;
    cursor: pointer;
    transition: all 0.25s ease;
  }}
  .lgb-dt-dot.active {{
    width: 22px;
    background: #dc2626;
  }}
  @media (max-width: 640px) {{
    .lgb-dt-wrap {{
      padding: 16px 10px 14px;
      border-radius: 14px;
    }}
    .lgb-dt-card {{
      flex: 0 0 158px;
      min-height: 138px;
      padding: 14px 10px 12px;
    }}
    .lgb-dt-logo {{
      max-width: 130px;
    }}
  }}
</style>
</head>
<body>
  <section class="lgb-dt-wrap notranslate" translate="no" aria-label="{tieu_de_an_toan}">
    <h2 class="lgb-dt-title">{tieu_de_an_toan}</h2>
    <div class="lgb-dt-controls">
      <button type="button" class="lgb-dt-btn" id="lgbPrev" aria-label="Xem đối tác trước" title="Trượt sang trái">&#8592;</button>
      <button type="button" class="lgb-dt-btn" id="lgbNext" aria-label="Xem đối tác tiếp theo" title="Trượt sang phải">&#8594;</button>
    </div>
    <div class="lgb-dt-stage">
      <div class="lgb-dt-viewport" id="lgbTrack">{day_the}</div>
    </div>
    <div class="lgb-dt-dots" id="lgbDots" aria-label="Trang đối tác"></div>
  </section>

  <script>
    (function () {{
      var track = document.getElementById("lgbTrack");
      var prevBtn = document.getElementById("lgbPrev");
      var nextBtn = document.getElementById("lgbNext");
      var dotsBox = document.getElementById("lgbDots");
      var wrap = document.querySelector(".lgb-dt-wrap");
      if (!track || !prevBtn || !nextBtn || !dotsBox) return;

      var paused = false;
      var autoMs = {auto_ms};

      function getStep() {{
        var card = track.querySelector(".lgb-dt-card");
        var cardW = card ? (card.offsetWidth + 16) : 204;
        var visible = Math.max(1, Math.floor(track.clientWidth / cardW));
        return Math.max(cardW, Math.min(cardW * 2, visible * cardW));
      }}

      function getMaxScroll() {{
        return Math.max(0, track.scrollWidth - track.clientWidth);
      }}

      function getPageCount() {{
        var maxS = getMaxScroll();
        if (maxS <= 8) return 1;
        return Math.min(6, Math.max(2, Math.ceil(maxS / getStep()) + 1));
      }}

      function renderDots() {{
        var pages = getPageCount();
        dotsBox.innerHTML = "";
        for (var i = 0; i < pages; i++) {{
          (function (idx) {{
            var dot = document.createElement("button");
            dot.type = "button";
            dot.className = "lgb-dt-dot";
            dot.setAttribute("aria-label", "Trang " + (idx + 1));
            dot.addEventListener("click", function () {{
              var maxS = getMaxScroll();
              var target = pages > 1 ? (maxS * idx) / (pages - 1) : 0;
              track.scrollTo({{ left: target, behavior: "smooth" }});
            }});
            dotsBox.appendChild(dot);
          }})(i);
        }}
        updateActiveDot();
      }}

      function updateActiveDot() {{
        var dots = dotsBox.querySelectorAll(".lgb-dt-dot");
        if (!dots.length) return;
        var maxS = getMaxScroll();
        var ratio = maxS > 0 ? Math.min(1, Math.max(0, track.scrollLeft / maxS)) : 0;
        var activeIdx = Math.round(ratio * (dots.length - 1));
        for (var i = 0; i < dots.length; i++) {{
          if (i === activeIdx) dots[i].classList.add("active");
          else dots[i].classList.remove("active");
        }}
      }}

      function slideNext() {{
        var maxS = getMaxScroll();
        if (maxS <= 8) return;
        if (track.scrollLeft >= maxS - 12) {{
          track.scrollTo({{ left: 0, behavior: "smooth" }});
        }} else {{
          track.scrollBy({{ left: getStep(), behavior: "smooth" }});
        }}
      }}

      function slidePrev() {{
        var maxS = getMaxScroll();
        if (maxS <= 8) return;
        if (track.scrollLeft <= 12) {{
          track.scrollTo({{ left: maxS, behavior: "smooth" }});
        }} else {{
          track.scrollBy({{ left: -getStep(), behavior: "smooth" }});
        }}
      }}

      prevBtn.addEventListener("click", slidePrev);
      nextBtn.addEventListener("click", slideNext);
      track.addEventListener("scroll", updateActiveDot, {{ passive: true }});
      window.addEventListener("resize", renderDots);

      wrap.addEventListener("mouseenter", function () {{ paused = true; }});
      wrap.addEventListener("mouseleave", function () {{ paused = false; }});
      wrap.addEventListener("touchstart", function () {{ paused = true; }}, {{ passive: true }});
      wrap.addEventListener("touchend", function () {{ paused = false; }}, {{ passive: true }});

      renderDots();

      if (autoMs > 0) {{
        setInterval(function () {{
          if (!paused) slideNext();
        }}, autoMs);
      }}
    }})();
  </script>
</body>
</html>
"""


def hien_thi_doi_tac_bao_tro(
    tieu_de: str = "Đối tác & Đơn vị bảo trợ",
    hien_apag: bool = True,
    tu_dong_giay: float = 4.0,
) -> None:
    """Hiển thị dải logo đối tác 1 hàng ngang duy nhất, có nút mũi tên ← → trượt mượt."""
    html_doc = _tao_html_doi_tac(tieu_de, hien_apag, tu_dong_giay)
    if not html_doc:
        return
    if hasattr(st, "iframe"):
        st.iframe(html_doc, height=325, alt=tieu_de)
    else:
        components.html(html_doc, height=325, scrolling=False)