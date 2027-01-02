# -*- coding: utf-8 -*-
import os
import streamlit as st
from pathlib import Path
from tempfile import NamedTemporaryFile
from core import auth
from core.config import BEN_VUNG, DATA, di_chuyen_tu_ban_cu
from giao_dien.van_ban_ui import doc_tep_van_ban, hien_thi_van_ban

ROOT = Path(__file__).resolve().parent.parent

# ==============================================================================
# TỐI ƯU HÓA KHOẢNG TRẮNG & RESPONSIVE (ĐỒNG BỘ VỚI TRANG GIỚI THIỆU)
# ==============================================================================
st.markdown("""
<style>
    .block-container {
        padding-top: 0.5rem !important;
        padding-bottom: 3rem !important;
        max-width: 900px !important;
    }

    @media screen and (max-width: 640px) {
        .block-container {
            padding-top: 0.3rem !important;
            padding-left: 0.8rem !important;
            padding-right: 0.8rem !important;
        }
    }

    [data-testid="stPageLink"] {
        background-color: #fcfcfc !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 6px 14px !important;
        transition: all 0.25s ease-in-out !important;
        width: fit-content !important;
        box-shadow: 0 1px 3px rgba(0,0,0,0.02) !important;
    }
    [data-testid="stPageLink"]:hover {
        background-color: #f1f5f9 !important;
        border-color: #cbd5e1 !important;
        box-shadow: 0 4px 12px rgba(0,0,0,0.06) !important;
        transform: translateY(-1px);
    }
    [data-testid="stPageLink"] span {
        font-family: 'Times New Roman', Times, serif !important;
        font-size: 15px !important;
        color: #003366 !important;
        font-weight: 600 !important;
    }
</style>
""", unsafe_allow_html=True)

st.page_link("giao_dien/cong_dan.py", label="Quay lại trang Hỏi đáp chính", icon="⬅️")
st.markdown("<hr style='margin: 8px 0 15px 0;'>", unsafe_allow_html=True)

# ==============================================================================
# CƠ CHẾ LƯU TRỮ FILE CỨNG BỀN VỮNG (.md, .txt, .docx)
# ==============================================================================
DATA_DIR = BEN_VUNG
DATA_FILE = DATA_DIR / "dieu_khoan.md"
_LEGACY_DATA_FILE = DATA / "dieu_khoan.md"


def load_terms_content() -> str:
    """Đọc nội dung điều khoản từ file bền vững đã lưu."""
    try:
        di_chuyen_tu_ban_cu(DATA_FILE, _LEGACY_DATA_FILE)
        if DATA_FILE.exists():
            content = DATA_FILE.read_text(encoding="utf-8")
            if content.strip():
                return content
    except Exception as e:
        st.error(f"Lỗi đọc file: {e}")
    return ""


def save_terms_content(content: str) -> bool:
    """Lưu vĩnh viễn nội dung điều khoản vào vùng bền vững (atomic write)."""
    tep_tam: Path | None = None
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=DATA_DIR,
                                prefix=".dieu_khoan_", suffix=".tmp", delete=False) as tf:
            tep_tam = Path(tf.name)
            tf.write(content)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tep_tam, DATA_FILE)
        tep_tam = None
        return True
    except Exception as e:
        st.error(f"Lỗi khi lưu tệp hệ thống: {e}")
        return False
    finally:
        if tep_tam is not None:
            tep_tam.unlink(missing_ok=True)


# Đọc mới nhất từ vùng lưu trữ bền vững để mọi phiên thấy ngay bản cập nhật
st.session_state["terms_content"] = load_terms_content()

# ==============================================================================
# PHÂN QUYỀN CÁN BỘ & ADMIN: TẢI FILE LÊN HOẶC SỬA THỦ CÔNG
# ==============================================================================
u = auth.nguoi_dang_nhap()
co_quyen_quan_tri = bool(u and u.get("vai_tro") in ("admin", "can_bo"))

if co_quyen_quan_tri:
    vai_tro_hien_thi = "Quản trị viên (Admin)" if u.get("vai_tro") == "admin" else "Cán bộ chuyên môn"
    with st.expander(
        "⚙️ QUẢN LÝ ĐIỀU KHOẢN SỬ DỤNG (Tải file lên / Sửa thủ công)",
        expanded=not bool(st.session_state["terms_content"]),
    ):
        st.info(f"Đang đăng nhập với quyền **{vai_tro_hien_thi}**. Mọi cập nhật sẽ được lưu vĩnh viễn và hiển thị ngay cho công dân.")

        tab_file, tab_soan = st.tabs(["📁 Tải file lên (.md, .txt, .docx)", "✍️ Sửa thủ công"])

        with tab_file:
            st.caption("Tải lên file Markdown, Text hoặc Word (.docx). Kiểm tra chữ, bảng và bố cục trong bản xem trước khi lưu.")
            uploaded_file = st.file_uploader(
                "Chọn file điều khoản tải lên",
                type=["md", "txt", "docx"],
                key="upload_terms_file",
            )

            if uploaded_file is not None:
                file_content = doc_tep_van_ban(uploaded_file)
                if file_content:
                    st.caption("Xem trước bố cục tài liệu:")
                    hien_thi_van_ban(file_content, key="lgb-van-ban-dieu-khoan-preview")

                    if st.button("🚀 Xác nhận cập nhật Điều khoản từ file", type="primary", use_container_width=True):
                        if save_terms_content(file_content):
                            st.session_state["terms_content"] = file_content
                            st.success("Đã cập nhật Điều khoản sử dụng từ file thành công!")
                            st.rerun()

        with tab_soan:
            st.caption("Chỉnh sửa trực tiếp nội dung Điều khoản sử dụng (hỗ trợ HTML hoặc Markdown).")
            updated_content = st.text_area(
                "Nội dung Điều khoản sử dụng:",
                value=st.session_state["terms_content"],
                height=320,
                key="manual_edit_terms",
            )
            if st.button("💾 Lưu nội dung sửa thủ công", type="primary", use_container_width=True):
                if save_terms_content(updated_content):
                    st.session_state["terms_content"] = updated_content
                    st.success("Đã lưu thay đổi thủ công thành công!")
                    st.rerun()

    st.markdown("<hr style='margin: 10px 0;'>", unsafe_allow_html=True)

# ==============================================================================
# HIỂN THỊ NỘI DUNG ĐIỀU KHOẢN (CÔNG DÂN CHỈ XEM, KHÔNG CÓ QUYỀN CHỈNH SỬA)
# ==============================================================================
display_content = st.session_state["terms_content"]

if not display_content.strip():
    st.info("📄 Chưa có nội dung Điều khoản sử dụng. Cán bộ hoặc Quản trị viên vui lòng đăng nhập để tải file lên hoặc nhập nội dung.")
else:
    hien_thi_van_ban(display_content, key="lgb-van-ban-dieu-khoan")
