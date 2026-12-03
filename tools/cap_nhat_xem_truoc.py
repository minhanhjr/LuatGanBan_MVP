"""Gắn thông tin chia sẻ vào HTML đầu tiên mà Streamlit gửi cho người đọc link."""

from html import escape
from pathlib import Path

import streamlit


TIEU_DE = "LUẬT GẦN BẢN - Chuyển đổi số: Không để ai bị bỏ lại phía sau"
MO_TA = "Trợ lý ảo hỗ trợ tra cứu thủ tục hành chính công cho người dân."


def cap_nhat(trang: Path) -> None:
    html = trang.read_text(encoding="utf-8")
    title = escape(TIEU_DE)
    description = escape(MO_TA)
    thong_tin = f"""<title>{title}</title>
    <meta name="description" content="{description}" />
    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="LUẬT GẦN BẢN" />
    <meta property="og:locale" content="vi_VN" />
    <meta property="og:url" content="https://luatganban.com/" />
    <meta property="og:title" content="{title}" />
    <meta property="og:description" content="{description}" />"""

    if thong_tin in html:
        return
    if html.count("<title>Streamlit</title>") != 1:
        raise ValueError("Mẫu HTML của Streamlit đã thay đổi. Cần kiểm tra thẻ title.")
    html = html.replace("<title>Streamlit</title>", thong_tin)
    # Giữ thiết lập tiếng Việt và chống dịch tự động của dự án.
    for the_cu in ('<html lang="en">', "<html>"):
        html = html.replace(the_cu, '<html lang="vi" translate="no" class="notranslate">', 1)
    if '<meta name="google" content="notranslate"' not in html:
        html = html.replace("<head>", '<head><meta name="google" content="notranslate" />', 1)
    trang.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    cap_nhat(Path(streamlit.__file__).parent / "static" / "index.html")

