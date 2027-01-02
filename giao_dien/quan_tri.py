# -*- coding: utf-8 -*-
"""Dashboard quản trị kho hướng dẫn - Cập nhật dùng PostgreSQL đầy đủ mọi tab.

Mỗi tab tương ứng một quyền trong core/auth.QUYEN. Cán bộ chỉ thấy tab mình
được cấp; quản trị viên thấy tất cả.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

import pandas as pd
import streamlit as st
from psycopg2.extras import RealDictCursor

from core import auth, kb, ngon_ngu as NN
from core.config import (AUDIO_BANK, CACHE_AUDIO, CACHE_SIMPLIFIED,
                         DANH_MUC_THU_TUC, ROOT)
from core.llm import (LoiQuota, danh_sach_model, dat_che_do_llm, ly_do_chan,
                        model_dang_dung, so_den, thu_khoi_phuc_paid_ngay,
                        trang_thai_llm, xoa_so_den)
from core.simplify import CAU_HOI_MAC_DINH, _cache_file, don_gian_hoa, xoa_cache_duyet_db
from core.translate import GLOSSARY_FILE
from giao_dien.van_ban_ui import (
    TEP_DIEU_KHOAN_AI_NGOAI,
    co_quyen_dang_dieu_khoan_ai_ngoai,
    doc_dieu_khoan_ai_ngoai,
    hien_thi_dieu_khoan_ai_ngoai,
    tai_khoan_sua_dieu_khoan_ai,
)

try:
    from core.config import DATA as _DATA_DIR
except ImportError:
    _DATA_DIR = ROOT / "data"

# Nhập các hàm DB từ core.database an toàn
try:
    from core.database import (
        can_bo_cap_nhat_thu_tuc,
        can_bo_doi_ten_thu_tuc,
        lay_tat_ca_thu_tuc,
        admin_lay_danh_sach_theo_trang_thai,
        admin_duyet_hoac_tu_choi,
        get_db_connection,
    )
except ImportError:
    can_bo_cap_nhat_thu_tuc = None
    can_bo_doi_ten_thu_tuc = None
    lay_tat_ca_thu_tuc = None
    admin_lay_danh_sach_theo_trang_thai = None
    admin_duyet_hoac_tu_choi = None
    get_db_connection = None

EXCEL_DIR = ROOT / "file_dichvucong"
EXCEL_DIR.mkdir(parents=True, exist_ok=True)

u = auth.nguoi_dang_nhap()
if not u:
    st.error("Bạn cần đăng nhập ở thanh bên trái.")
    st.stop()

st.title("🛠️ Quản trị kho hướng dẫn")
st.caption(f"Đang đăng nhập: **{u.get('mo_ta') or u['ten_dang_nhap']}** · "
           f"{'Quản trị viên (toàn quyền)' if auth.la_admin() else 'Cán bộ / Giảng viên / CTV ngôn ngữ'}")
st.caption("Kho hướng dẫn thủ tục được lưu trong cơ sở dữ liệu PostgreSQL.")

TAB_DEF = [
    ("kho_thu_tuc",      "📊 Kho thủ tục (DB)"),
    ("cap_nhat_du_lieu", "📥 Cập nhật dữ liệu"),
    ("cau_tra_loi",      "✅ Kiểm duyệt câu trả lời (DB)"),
    ("tu_vung_giong",    "🗣️ Từ vựng & giọng đọc"),
    ("bo_nho_tam",       "🧹 Bộ nhớ tạm"),
    ("phan_hoi",         "💬 Phản hồi & Nhật ký (IS-02)"),
    ("kpi",              "📈 Bảng KPI tự động (KT12)"),
]
duoc_phep = [
    (q, nhan) for q, nhan in TAB_DEF
    if (q in ("phan_hoi", "kpi") and auth.quyen_cua(u)) or (q not in ("phan_hoi", "kpi") and auth.co_quyen(q))
]
if co_quyen_dang_dieu_khoan_ai_ngoai():
    duoc_phep.append(("dieu_khoan_ai_ngoai", "📄 Điều khoản AI ngoài"))
if not duoc_phep:
    st.warning("Tài khoản của bạn chưa được cấp quyền nào trên trang này.")
    st.stop()

tabs = dict(zip([q for q, _ in duoc_phep], st.tabs([n for _, n in duoc_phep])))

GIOI_HAN_TEP = 2 * 1024 * 1024
GIOI_HAN_NOI_DUNG = 15_000


def _kiem_tra_noi_dung(van_ban: str) -> str:
    van_ban = van_ban.strip()
    if "\x00" in van_ban or not any(ky_tu.isalnum() for ky_tu in van_ban):
        raise ValueError("Điều khoản phải có nội dung bằng chữ. Nếu tệp PDF là ảnh scan, hãy dùng bản Word hoặc TXT.")
    if len(van_ban) > GIOI_HAN_NOI_DUNG:
        raise ValueError("Nội dung quá dài. Hãy chỉ tải phần điều khoản AI bên ngoài (tối đa 15.000 ký tự).")
    return van_ban


def trich_xuat_dieu_khoan(ten_tep: str, du_lieu: bytes) -> str:
    if not du_lieu or len(du_lieu) > GIOI_HAN_TEP:
        raise ValueError("Hãy chọn tệp có nội dung và dung lượng tối đa 2 MB.")
    duoi_tep = Path(ten_tep).suffix.lower()
    if duoi_tep == ".txt":
        try:
            return _kiem_tra_noi_dung(du_lieu.decode("utf-8-sig"))
        except UnicodeError as exc:
            raise ValueError("Tệp TXT cần được lưu dưới dạng UTF-8.") from exc

    if duoi_tep == ".docx":
        from docx import Document
        from docx.text.paragraph import Paragraph

        tep = io.BytesIO(du_lieu)
        try:
            with ZipFile(tep) as goi:
                if sum(tep_nen.file_size for tep_nen in goi.infolist()) > 10 * 1024 * 1024:
                    raise ValueError("Tệp Word quá lớn sau khi giải nén.")
            tep.seek(0)
            doc = Document(tep)
            cac_doan = []
            for khoi in doc.iter_inner_content():
                if isinstance(khoi, Paragraph):
                    cac_doan.append(khoi.text)
                else:
                    for hang in khoi.rows:
                        cac_doan.append(" | ".join(o.text for o in hang.cells))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Không đọc được tệp Word. Hãy chọn một tệp .docx hợp lệ.") from exc
        return _kiem_tra_noi_dung("\n\n".join(doan for doan in cac_doan if doan.strip()))

    if duoi_tep == ".pdf":
        import pdfplumber

        try:
            with pdfplumber.open(io.BytesIO(du_lieu)) as pdf:
                if len(pdf.pages) > 15:
                    raise ValueError("Tệp PDF được giới hạn 15 trang. Hãy chỉ tải phần điều khoản AI bên ngoài.")
                cac_trang = [trang.extract_text() or "" for trang in pdf.pages]
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Không đọc được tệp PDF. Hãy chọn bản PDF có chữ hoặc dùng Word.") from exc
        if any(not trang.strip() for trang in cac_trang):
            raise ValueError("Có trang PDF không trích được chữ. Hãy dùng bản Word hoặc tệp văn bản để tránh thiếu nội dung.")
        return _kiem_tra_noi_dung("\n\n".join(cac_trang))

    raise ValueError("Hãy chọn tệp Word (.docx), PDF có chữ hoặc TXT.")


def luu_dieu_khoan_ai_ngoai(ten_tep: str, noi_dung: str, dinh_dang=None) -> None:
    tai_khoan = tai_khoan_sua_dieu_khoan_ai()
    if tai_khoan is None:
        raise PermissionError("Chỉ quản trị viên và cán bộ đang hoạt động được cập nhật điều khoản.")
    ban = {
        "noi_dung": _kiem_tra_noi_dung(noi_dung),
        "ten_tep": Path(ten_tep.replace("\\", "/")).name,
        "nguoi_cap_nhat": tai_khoan["ten_dang_nhap"],
        "cap_nhat_luc": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if dinh_dang:
        ban["dinh_dang"] = dinh_dang
    thu_muc = TEP_DIEU_KHOAN_AI_NGOAI.parent
    thu_muc.mkdir(parents=True, exist_ok=True)
    tep_tam = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=thu_muc, delete=False) as tep:
            tep_tam = Path(tep.name)
            json.dump(ban, tep, ensure_ascii=False)
            tep.flush()
            os.fsync(tep.fileno())
        os.replace(tep_tam, TEP_DIEU_KHOAN_AI_NGOAI)
    finally:
        if tep_tam is not None:
            tep_tam.unlink(missing_ok=True)


def hien_thi_quan_ly_dieu_khoan_ai_ngoai() -> None:
    if not co_quyen_dang_dieu_khoan_ai_ngoai():
        return

    ban = doc_dieu_khoan_ai_ngoai()
    khoa_noi_dung = "is20_noi_dung_soan"
    khoa_tep = "is20_ten_tep_soan"
    st.session_state.setdefault(khoa_noi_dung, ban.get("noi_dung", ""))
    st.session_state.setdefault(khoa_tep, ban.get("ten_tep", ""))

    khoa_mau = "is20_dinh_dang_tep"
    st.session_state.setdefault(khoa_mau, (ban.get("noi_dung", ""), ban.get("dinh_dang")))

    st.subheader("Điều khoản khi chuyển sang AI bên ngoài")
    st.caption("Soạn trực tiếp hoặc lấy nội dung từ tệp. Chọn Lưu và hiển thị để công bố.")
    tep = st.file_uploader(
        "Chọn Word (.docx), PDF có chữ hoặc TXT (tối đa 2 MB)",
        type=["docx", "pdf", "txt"],
        key="is20_tep_dieu_khoan",
    )
    if tep is not None and st.button("Đưa nội dung tệp vào ô soạn thảo", key="is20_nhap_tep"):
        try:
            data = tep.getvalue()
            noi_dung = trich_xuat_dieu_khoan(tep.name, data)
            dinh_dang = None
            if tep.name.lower().endswith(".docx"):
                from core.van_ban_word import docx_sang_html
                try:
                    dinh_dang = {"word": docx_sang_html(data)}
                except Exception as exc:
                    raise ValueError("Không đọc được định dạng của tệp Word.") from exc
            elif tep.name.lower().endswith(".pdf"):
                dinh_dang = {"pdf": base64.b64encode(data).decode("ascii")}
        except ValueError as exc:
            st.warning(str(exc))
        else:
            st.session_state[khoa_noi_dung] = noi_dung
            st.session_state[khoa_tep] = tep.name
            st.session_state[khoa_mau] = (noi_dung, dinh_dang)

    noi_dung = st.text_area("Nội dung điều khoản", key=khoa_noi_dung, height=270,
                           max_chars=GIOI_HAN_NOI_DUNG)
    goc, mau = st.session_state[khoa_mau]
    mau_dang_dung = mau if noi_dung.strip() == goc else None
    if mau_dang_dung:
        with st.expander("Xem trước định dạng tệp"):
            hien_thi_dieu_khoan_ai_ngoai(noi_dung, mau_dang_dung, key="is20_nhap")
    elif mau:
        st.caption("Nội dung đã sửa thủ công sẽ được lưu dưới dạng văn bản thuần.")
    if st.button("Lưu và hiển thị", key="is20_luu_dieu_khoan", type="primary"):
        try:
            luu_dieu_khoan_ai_ngoai(st.session_state[khoa_tep], noi_dung, mau_dang_dung)
        except (ValueError, PermissionError) as exc:
            st.error(str(exc))
        except OSError:
            st.error("Chưa lưu được bản mới. Vui lòng thử lại hoặc báo quản trị viên.")
        else:
            st.success("Đã lưu. Hộp thoại sẽ hiện điều khoản mới.")
            ban = doc_dieu_khoan_ai_ngoai()

    if ban:
        with st.expander("Xem điều khoản đang công bố"):
            if ban.get("ten_tep"):
                st.text(f"Tệp nguồn: {ban['ten_tep']}")
            st.text(f"Cập nhật: {ban.get('nguoi_cap_nhat', '')} · {ban.get('cap_nhat_luc', '')}")
            hien_thi_dieu_khoan_ai_ngoai(ban["noi_dung"], ban.get("dinh_dang"), key="is20_cong_bo")
    else:
        st.info("Chưa có điều khoản được công bố.")


if "dieu_khoan_ai_ngoai" in tabs:
    with tabs["dieu_khoan_ai_ngoai"]:
        hien_thi_quan_ly_dieu_khoan_ai_ngoai()


# =========================================================== 1 · KHO THỦ TỤC
if "kho_thu_tuc" in tabs:
    with tabs["kho_thu_tuc"]:
        try:
            ds_db = lay_tat_ca_thu_tuc() if lay_tat_ca_thu_tuc else []
        except Exception as e:
            st.error(f"Lỗi đọc DB: {e}")
            ds_db = []

        rows = []
        so_an, so_da_duyet = 0, 0
        for r in ds_db:
            trang_thai_hien_thi = ""
            if r["trang_thai"] == "da_duyet":
                trang_thai_hien_thi = "✅ Đã duyệt"
                so_da_duyet += 1
            elif r["trang_thai"] == "cho_duyet":
                trang_thai_hien_thi = "🟡 Chờ duyệt"
            elif r["trang_thai"] == "tu_choi":
                trang_thai_hien_thi = "❌ Từ chối"
                so_an += 1
                
            rows.append({
                "Mã": r["ma_thu_tuc"], 
                "Tên thủ tục": r["ten_thu_tuc"],
                "Cập nhật bởi": r.get("nguoi_tao", "System"),
                "Ký tự": len(r.get("noi_dung_tieng_viet", "") or ""), 
                "Trạng thái": trang_thai_hien_thi,
            })
            
        df = pd.DataFrame(rows)

        with st.container(key="lgb-kho-metrics"):
            c = st.columns(4)
            c[0].metric("Tổng Thủ tục trong DB", len(df))
            c[1].metric("Đã duyệt (Hiện trên web)", so_da_duyet)
            c[2].metric("Chờ duyệt", len(df) - so_da_duyet - so_an)
            c[3].metric("Từ chối (Ẩn)", so_an)

        st.divider()
        st.subheader("Cán bộ: Sửa nội dung (Lưu nháp / Chờ duyệt)")
        st.caption("Chỉnh sửa nội dung tại đây. Lưu ý: Mọi sửa đổi sẽ bị chuyển thành trạng thái **'Chờ duyệt'** "
                   "và bài viết sẽ tạm ẩn khỏi người dân cho đến khi Admin duyệt.")

        with st.container(key="lgb-meo-bang"):
            st.caption("Trên điện thoại, vuốt bảng sang ngang để xem các cột còn lại.")
        df_sua = st.data_editor(
            df, use_container_width=True, hide_index=True, key="ed_kho",
            column_config={
                "Mã": st.column_config.TextColumn(disabled=True, width="small"),
                "Tên thủ tục": st.column_config.TextColumn(width="large"),
                "Cập nhật bởi": st.column_config.TextColumn(disabled=True),
                "Ký tự": st.column_config.NumberColumn(disabled=True),
                "Trạng thái": st.column_config.TextColumn(disabled=True),
            },
        )

        if st.button("💾 Lưu thay đổi (Gửi yêu cầu duyệt)", type="primary", use_container_width=True):
            goc = df.set_index("Mã").to_dict("index")
            n = 0
            for _, r in df_sua.iterrows():
                key = r["Mã"]
                cu = goc.get(key, {})
                if str(r["Tên thủ tục"]).strip() != str(cu.get("Tên thủ tục", "")):
                    if can_bo_doi_ten_thu_tuc:
                        try:
                            can_bo_doi_ten_thu_tuc(
                                ma_tt=key,
                                ten_tt_moi=str(r["Tên thủ tục"]).strip(),
                                nguoi_thuc_hien=u.get("ten_dang_nhap", "can_bo"),
                            )
                            n += 1
                        except Exception as e:
                            st.error(f"Lỗi: {e}")
            if n > 0:
                kb.reload_kb()
                xoa_cache_duyet_db()
                st.cache_data.clear()
                st.success(f"Đã đổi tên {n} thủ tục (giữ nguyên nội dung gốc) và chuyển sang CHỜ DUYỆT.")
                st.rerun()


# =========================================================== 2 · CẬP NHẬT DỮ LIỆU
if "cap_nhat_du_lieu" in tabs:
    with tabs["cap_nhat_du_lieu"]:
        st.subheader("📥 Cập nhật dữ liệu từ file Excel / PDF")
        st.caption("Tải tệp dịch vụ công mới lên hệ thống để thực hiện bóc tách tự động vào Cơ sở dữ liệu PostgreSQL.")

        # Khối tải tệp trực tiếp từ trình duyệt
        uploaded_files = st.file_uploader(
            "📤 Chọn hoặc kéo thả tệp mới (Excel .xlsx hoặc PDF .pdf)",
            type=["xlsx", "pdf"],
            accept_multiple_files=True,
            key="uploader_tthc"
        )

        if uploaded_files:
            saved_count = 0
            EXCEL_DIR.mkdir(parents=True, exist_ok=True)
            for uploaded_file in uploaded_files:
                raw_bytes = uploaded_file.getbuffer()
                if len(raw_bytes) > GIOI_HAN_TEP:
                    st.error(f"❌ Tệp `{uploaded_file.name}` vượt quá giới hạn {GIOI_HAN_TEP // (1024 * 1024)} MB.")
                    continue
                safe_name = Path(uploaded_file.name).name
                if not safe_name or safe_name in (".", ".."):
                    st.error(f"❌ Tên tệp không hợp lệ: `{uploaded_file.name}`.")
                    continue
                target_path = EXCEL_DIR / safe_name
                with open(target_path, "wb") as f:
                    f.write(raw_bytes)
                saved_count += 1
            if saved_count:
                st.success(f"✅ Đã tải lên thành công {saved_count} tệp vào thư mục `file_dichvucong/`!")

        st.divider()
        st.markdown("### 📂 Danh sách tệp nguồn hiện có trên máy chủ")
        
        files = list(EXCEL_DIR.glob("*.xlsx")) + list(EXCEL_DIR.glob("*.pdf"))
        if files:
            st.write(f"Tìm thấy **{len(files)}** tệp tài liệu:")
            for f in files:
                col_f1, col_f2 = st.columns([4, 1])
                col_f1.markdown(f"📄 **{f.name}** (`{f.stat().st_size / 1024:.1f} KB`)")
                if col_f2.button("🗑️ Xóa tệp", key=f"del_{f.name}"):
                    f.unlink()
                    st.toast(f"Đã xóa tệp {f.name}")
                    st.rerun()
        else:
            st.info("Chưa có tệp tài liệu nào trong thư mục `file_dichvucong/`.")

        st.divider()
        st.markdown("### ⚙️ Bóc tách & Đồng bộ vào CSDL")
        if st.button("🚀 Chạy bóc tách dữ liệu thủ tục (extract_tthc.py)", type="primary", use_container_width=True):
            with st.spinner("Đang bóc tách và trích xuất dữ liệu thủ tục vào PostgreSQL..."):
                try:
                    res = subprocess.run([sys.executable, "tools/extract_tthc.py"], capture_output=True, text=True, timeout=180)
                    if res.returncode == 0:
                        st.success("🎉 Trích xuất và bóc tách dữ liệu thành công!")
                        if res.stdout.strip():
                            st.code(res.stdout)
                        kb.reload_kb()
                        xoa_cache_duyet_db()
                        st.cache_data.clear()
                    else:
                        st.error("Có lỗi xảy ra trong quá trình bóc tách:")
                        st.code(res.stderr)
                except Exception as ex:
                    st.error(f"Lỗi thực thi: {ex}")


# =========================================================== 3 · KIỂM DUYỆT CÂU TRẢ LỜI
if "cau_tra_loi" in tabs:
    with tabs["cau_tra_loi"]:
        st.subheader("Admin: Phê duyệt Thủ tục (PostgreSQL)")
        st.caption("Chỉ những thủ tục có trạng thái **'Đã duyệt'** mới hiển thị bên phía Người dân.")
        la_admin_duyet = auth.la_admin()
        if not la_admin_duyet:
            st.info("Bạn đang xem ở chế độ chỉ đọc. Chỉ **Quản trị viên (Admin)** mới có quyền ký duyệt, từ chối hoặc gỡ thủ tục khỏi cổng người dân.")

        if admin_lay_danh_sach_theo_trang_thai:
            try:
                ds_cho_duyet = admin_lay_danh_sach_theo_trang_thai('cho_duyet')
                ds_da_duyet = admin_lay_danh_sach_theo_trang_thai('da_duyet')
            except Exception as e:
                st.error(f"Lỗi đọc danh sách kiểm duyệt từ CSDL: {e}")
                ds_cho_duyet, ds_da_duyet = [], []

            c = st.columns(2)
            c[0].metric("Bài đang chờ duyệt", len(ds_cho_duyet))
            c[1].metric("Bài đã duyệt (Live)", len(ds_da_duyet))

            if ds_cho_duyet:
                st.markdown("### Danh sách bài chờ duyệt")
                for r in ds_cho_duyet:
                    with st.expander(f"🟡 {r['ma_thu_tuc']} - {r['ten_thu_tuc']}"):
                        st.caption(f"Cập nhật lần cuối bởi: {r.get('nguoi_tao', 'N/A')}")
                        st.text_area("Nội dung", r.get("noi_dung_tieng_viet", ""), height=100, disabled=True, key=f"txt_{r['ma_thu_tuc']}")

                        if la_admin_duyet:
                            col1, col2 = st.columns(2)
                            if col1.button("✅ Phê duyệt (Hiển thị ngay)", key=f"duyet_{r['ma_thu_tuc']}", type="primary"):
                                try:
                                    admin_duyet_hoac_tu_choi(r['ma_thu_tuc'], "da_duyet", u.get("ten_dang_nhap", "admin"))
                                    kb.reload_kb()
                                    xoa_cache_duyet_db()
                                    st.cache_data.clear()
                                    st.success("Đã phê duyệt và cập nhật ngay lên trang người dân.")
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Lỗi khi phê duyệt: {e}")
                            if col2.button("❌ Từ chối", key=f"tu_choi_{r['ma_thu_tuc']}"):
                                try:
                                    admin_duyet_hoac_tu_choi(r['ma_thu_tuc'], "tu_choi", u.get("ten_dang_nhap", "admin"))
                                    kb.reload_kb()
                                    xoa_cache_duyet_db()
                                    st.cache_data.clear()
                                    st.warning("Đã từ chối.")
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Lỗi khi từ chối: {e}")
            else:
                st.info("Hiện không có bài viết nào cần duyệt.")

            if ds_da_duyet:
                st.markdown("---")
                st.markdown(f"### Danh sách bài ĐÃ duyệt ({len(ds_da_duyet)} thủ tục — có thể gỡ xuống)")
                tu_khoa_duyet = st.text_input("🔎 Lọc bài đã duyệt theo mã hoặc tên", key="loc_da_duyet").strip().lower()
                ds_hien_duyet = [
                    r for r in ds_da_duyet
                    if not tu_khoa_duyet
                    or tu_khoa_duyet in (r.get("ma_thu_tuc") or "").lower()
                    or tu_khoa_duyet in (r.get("ten_thu_tuc") or "").lower()
                ]
                for r in ds_hien_duyet:
                    with st.expander(f"✅ {r['ma_thu_tuc']} - {r['ten_thu_tuc']}"):
                        if la_admin_duyet:
                            if st.button("Hủy phê duyệt (Gỡ khỏi Web)", key=f"huy_{r['ma_thu_tuc']}"):
                                try:
                                    admin_duyet_hoac_tu_choi(r['ma_thu_tuc'], "tu_choi", u.get("ten_dang_nhap", "admin"))
                                    kb.reload_kb()
                                    xoa_cache_duyet_db()
                                    st.cache_data.clear()
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Lỗi khi hủy phê duyệt: {e}")
                        else:
                            st.caption("Chỉ Quản trị viên (Admin) mới có quyền gỡ thủ tục khỏi cổng người dân.")
        else:
            st.error("Chưa kết nối được Database.")


# =========================================================== 4 · TỪ VỰNG & GIỌNG ĐỌC
if "tu_vung_giong" in tabs:
    with tabs["tu_vung_giong"]:
        st.subheader("Quản lý từ vựng và cấu hình giọng đọc")
        st.markdown("Kiểm tra từ điển dịch thuật, kho thu âm bản địa và trạng thái mô hình.")
        if GLOSSARY_FILE.exists():
            st.caption(f"Đường dẫn từ điển: `{GLOSSARY_FILE.name}`")
            try:
                if GLOSSARY_FILE.suffix.lower() == ".csv":
                    with GLOSSARY_FILE.open(encoding="utf-8-sig", newline="") as f:
                        glossary_rows = [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]
                else:
                    raw_g = json.loads(GLOSSARY_FILE.read_text(encoding="utf-8"))
                    glossary_rows = raw_g if isinstance(raw_g, list) else [{"khóa": k, "giá trị": v} for k, v in raw_g.items()]
                st.write(f"Số lượng thuật ngữ dịch đã nạp: **{len(glossary_rows)}**")
                if glossary_rows:
                    st.dataframe(pd.DataFrame(glossary_rows), use_container_width=True, hide_index=True)
            except Exception as exc:
                st.warning(f"Không đọc được từ điển: {exc}")
        else:
            st.info("Chưa có tệp từ điển tùy chỉnh.")

        st.markdown("### Kho giọng đọc bản địa (`audio_bank`)")
        idx_path = AUDIO_BANK / "index.json"
        if idx_path.exists():
            try:
                idx_audio = json.loads(idx_path.read_text(encoding="utf-8"))
                bang_audio = []
                for ma_nn, ten_nn in [("mong", "Tiếng Mông"), ("dao", "Tiếng Dao"), ("tay", "Tiếng Tày")]:
                    sys_map = idx_audio.get(f"he_thong_{ma_nn}") or {}
                    tt_map = idx_audio.get("theo_thu_tuc" if ma_nn == "mong" else f"theo_thu_tuc_{ma_nn}") or {}
                    so_sys = sum(1 for rel in sys_map.values() if rel and (AUDIO_BANK / rel).exists())
                    so_tt = sum(1 for rel in tt_map.values() if rel and (AUDIO_BANK / rel).exists())
                    bang_audio.append({"Ngôn ngữ": ten_nn, "Câu hệ thống": so_sys, "Thủ tục có thu âm": so_tt})
                st.dataframe(pd.DataFrame(bang_audio), use_container_width=True, hide_index=True)
            except Exception as exc:
                st.warning(f"Không đọc được chỉ mục audio_bank: {exc}")

        st.markdown("### Trạng thái Mô hình LLM & Tự động chuyển Credit ↔ Free")
        try:
            tt_llm = trang_thai_llm()
            current_model = model_dang_dung()
            nhan_che_do = {
                "auto": "Auto (ưu tiên Paid Credit, hết tự chuyển Free & tự dò lại)",
                "paid": "Chỉ dùng Key Paid (Credit)",
                "free": "Chỉ dùng Key Free (AI Studio Free Tier)",
            }
            c_l1, c_l2, c_l3 = st.columns(3)
            c_l1.metric("Chế độ key", tt_llm["che_do"].upper())
            c_l2.metric(
                "Đang phục vụ",
                "💳 Key Paid" if tt_llm["dang_dung"] == "paid" else ("🆓 Key Free" if tt_llm["dang_dung"] == "free" else "Chưa có key"),
            )
            c_l3.metric(
                "Key dự phòng Free",
                "Đã cấu hình" if tt_llm["co_key_free"] else "Chưa cài (.env)",
            )
            if tt_llm["paid_het_credit"]:
                st.warning(
                    f"Key Paid đang tạm đánh dấu hết credit/quota (tự thử lại sau {tt_llm['con_lai_giay_thu_lai']}s). "
                    + (f"Chi tiết: `{tt_llm['ly_do_paid']}`" if tt_llm["ly_do_paid"] else "")
                )
            elif not tt_llm["co_key_free"]:
                st.info("Mẹo: Thêm `GEMINI_API_KEY_FREE=...` vào `/opt/luatganban/.env` để tự động chuyển sang bản Free ngay khi hết credit.")
            st.caption(f"Model đang chọn: **{current_model}** · {nhan_che_do.get(tt_llm['che_do'], '')}")

            if auth.la_admin():
                ca1, ca2 = st.columns([2, 1])
                chon_cd = ca1.selectbox(
                    "Chế độ chuyển đổi key Gemini",
                    options=["auto", "paid", "free"],
                    index=["auto", "paid", "free"].index(tt_llm["che_do"]),
                    format_func=lambda x: nhan_che_do[x],
                    key="sel_che_do_llm",
                )
                if ca1.button("💾 Áp dụng chế độ Gemini", key="btn_luu_che_do_llm"):
                    try:
                        dat_che_do_llm(chon_cd)
                        xoa_so_den()
                        st.success(f"Đã chuyển sang chế độ `{chon_cd}`.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Không lưu được chế độ: {exc}")
                with ca2:
                    st.write("")
                    st.write("")
                    if st.button("🔄 Kiểm tra lại Credit ngay", key="btn_probe_paid_llm"):
                        ok_p, msg_p = thu_khoi_phuc_paid_ngay()
                        if ok_p:
                            st.success(msg_p)
                        else:
                            st.warning(msg_p)
        except Exception as exc:
            st.info(f"Không lấy được trạng thái LLM hiện tại: {exc}")


# =========================================================== 5 · BỘ NHỚ TẠM
if "bo_nho_tam" in tabs:
    with tabs["bo_nho_tam"]:
        st.subheader("Dọn dẹp bộ nhớ tạm & Cache")
        st.caption("Xóa các tệp cache tạm thời để giải phóng dung lượng VPS (tuyệt đối không chạm vào dữ liệu bền vững hay cấu hình điều khoản).")

        c1, c2 = st.columns(2)
        with c1:
            if st.button("🧹 Xóa cache âm thanh (CACHE_AUDIO)"):
                if CACHE_AUDIO.exists():
                    shutil.rmtree(CACHE_AUDIO)
                    CACHE_AUDIO.mkdir(parents=True, exist_ok=True)
                    st.success("Đã xóa cache âm thanh thành công!")
                else:
                    st.info("Thư mục cache âm thanh trống.")
        with c2:
            xoa_ca_tt = st.checkbox(
                "Xóa cả bản tóm tắt thủ tục đã làm nóng (tt_*.json)",
                value=False,
                key="chk_xoa_tt_cache",
            )
            xac_nhan_cache = st.checkbox(
                "Xác nhận xóa bộ nhớ tạm rút gọn",
                value=False,
                key="chk_xn_xoa_cache",
            )
            if st.button("🧹 Xóa cache rút gọn (CACHE_SIMPLIFIED)", disabled=not xac_nhan_cache):
                if CACHE_SIMPLIFIED.exists():
                    da_xoa = 0
                    for p in CACHE_SIMPLIFIED.iterdir():
                        if not p.is_file():
                            continue
                        if not xoa_ca_tt and p.name.startswith("tt_"):
                            continue
                        p.unlink(missing_ok=True)
                        da_xoa += 1
                    st.success(f"Đã xóa {da_xoa} tệp cache rút gọn" + (" (bao gồm tt_*.json)." if xoa_ca_tt else " (giữ nguyên các bản tt_*.json đã làm nóng)."))
                else:
                    st.info("Thư mục cache rút gọn trống.")


# =========================================================== 6 · PHẢN HỒI & NHẬT KÝ (IS-02)
if "phan_hoi" in tabs:
    with tabs["phan_hoi"]:
        from core.kpi import doc_phan_hoi

        st.subheader("💬 Nhật ký phản hồi & Đánh giá câu trả lời (IS-02)")
        st.caption(
            "Tuân thủ R6: Hệ thống chỉ ghi nhận số liệu không định danh (thời gian, thủ tục, ngôn ngữ, "
            "đánh giá mức độ hiểu và lượt kết nối cán bộ/Messenger) phục vụ đo KPI M2 và nhật ký tuần HĐ3.4; "
            "tuyệt đối không lưu giọng nói hay thông tin cá nhân."
        )

        ban_ghi_list = doc_phan_hoi()

        if not ban_ghi_list:
            st.info("Chưa có dữ liệu phản hồi nào được ghi nhận. Khi người dân bấm đánh giá (Hiểu được / Chưa hiểu) hoặc yêu cầu cán bộ hỗ trợ, dữ liệu sẽ hiển thị tại đây.")
        else:
            df_log = pd.DataFrame(ban_ghi_list)
            for cot in ["thoi_gian", "ngay", "loai", "ma_thu_tuc", "ten_thu_tuc", "ngon_ngu", "tin_cay"]:
                if cot not in df_log.columns:
                    df_log[cot] = ""

            df_log = df_log.sort_values(by="thoi_gian", ascending=False).reset_index(drop=True)

            # Chỉ số tổng hợp & KPI M2
            so_hieu = int((df_log["loai"] == "danh_gia_hieu").sum())
            so_chua_hieu = int((df_log["loai"] == "danh_gia_chua_hieu").sum())
            so_can_cb = int((df_log["loai"] == "can_can_bo").sum())
            tong_dg = so_hieu + so_chua_hieu
            ty_le_chua_hieu = f"{(so_chua_hieu / tong_dg * 100):.1f}%" if tong_dg > 0 else "—"

            with st.container(key="lgb-phan-hoi-metrics"):
                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("Tổng lượt ghi nhận", len(df_log))
                m2.metric("👍 Hiểu được", so_hieu)
                m3.metric("👎 Chưa hiểu", so_chua_hieu)
                m4.metric("Tỷ lệ chưa hiểu (M2)", ty_le_chua_hieu)
                m5.metric("🙋 Cần cán bộ / Messenger", so_can_cb)

            st.divider()

            # Bộ lọc theo thủ tục / ngày / loại phản hồi
            NHAN_LOAI = {
                "danh_gia_hieu": "👍 Hiểu được",
                "danh_gia_chua_hieu": "👎 Chưa hiểu",
                "can_can_bo": "🙋 Cần cán bộ / Messenger",
            }
            NHAN_NGON_NGU = {n.ma: n.ten for n in NN.DANH_SACH}

            f1, f2, f3 = st.columns([2, 1.2, 1.3])
            ds_thu_tuc = ["Tất cả thủ tục"] + sorted([x for x in df_log["ten_thu_tuc"].dropna().unique() if str(x).strip()])
            ds_ngay = ["Tất cả các ngày"] + sorted([x for x in df_log["ngay"].dropna().unique() if str(x).strip()], reverse=True)
            ds_loai = ["Tất cả loại", "👍 Hiểu được", "👎 Chưa hiểu", "🙋 Cần cán bộ / Messenger"]

            chon_tt = f1.selectbox("Lọc theo thủ tục", ds_thu_tuc, key="loc_ph_thu_tuc")
            chon_ngay = f2.selectbox("Lọc theo ngày", ds_ngay, key="loc_ph_ngay")
            chon_loai = f3.selectbox("Lọc theo loại", ds_loai, key="loc_ph_loai")

            df_loc = df_log.copy()
            df_loc["Loại phản hồi"] = df_loc["loai"].map(lambda x: NHAN_LOAI.get(x, x))
            df_loc["Ngôn ngữ"] = df_loc["ngon_ngu"].map(lambda x: NHAN_NGON_NGU.get(x, x))

            if chon_tt != "Tất cả thủ tục":
                df_loc = df_loc[df_loc["ten_thu_tuc"] == chon_tt]
            if chon_ngay != "Tất cả các ngày":
                df_loc = df_loc[df_loc["ngay"] == chon_ngay]
            if chon_loai != "Tất cả loại":
                df_loc = df_loc[df_loc["Loại phản hồi"] == chon_loai]

            df_hien_thi = df_loc[[
                "thoi_gian", "ngay", "Loại phản hồi", "ma_thu_tuc", "ten_thu_tuc", "Ngôn ngữ", "tin_cay"
            ]].rename(columns={
                "thoi_gian": "Thời gian",
                "ngay": "Ngày",
                "ma_thu_tuc": "Mã thủ tục",
                "ten_thu_tuc": "Tên thủ tục",
                "tin_cay": "Độ tin cậy AI",
            })

            st.dataframe(df_hien_thi, use_container_width=True, hide_index=True)

            csv_bytes = df_hien_thi.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="⬇️ Xuất nhật ký phản hồi ra tệp CSV (HĐ3.4)",
                data=csv_bytes,
                file_name=f"nhat_ky_phan_hoi_LGB_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
                type="primary",
                use_container_width=True,
            )


# =========================================================== 7 · BẢNG KPI TỰ ĐỘNG (KT12)
if "kpi" in tabs:
    with tabs["kpi"]:
        from core.kpi import doc_nhat_ky, doc_phan_hoi, tinh_chi_so_kpi

        st.subheader("📈 Bảng KPI tự động — Luật Gần Bản (KT12)")
        st.caption(
            "Tổng hợp tự động các chỉ số K11 (kiểm duyệt), M1 (lượt tương tác), M2 (mức độ hiểu) "
            "và M3 (tốc độ phản hồi ≤ 5 giây) từ PostgreSQL và nhật ký không định danh."
        )

        try:
            ds_kpi_db = lay_tat_ca_thu_tuc() if lay_tat_ca_thu_tuc else []
        except Exception:
            ds_kpi_db = []
        kpi = tinh_chi_so_kpi(ds_kpi_db, doc_phan_hoi(), doc_nhat_ky())

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("K11 · Đã duyệt / Tổng", f"{kpi['so_da_duyet']}/{kpi['tong_thu_tuc']}", f"{kpi['ty_le_duyet_k11']}%")
        c2.metric("M1 · Tổng lượt tương tác", kpi["tong_luot_tra_cuu_m1"])
        c3.metric(
            "M2 · Tỷ lệ hiểu được",
            f"{kpi['ty_le_hieu']}%" if kpi["ty_le_hieu"] is not None else "—",
            f"Chưa hiểu: {kpi['ty_le_chua_hieu_m2']}%" if kpi["ty_le_chua_hieu_m2"] is not None else "Chưa có đánh giá",
        )
        c4.metric(
            "M3 · Phản hồi TB",
            f"{kpi['tb_phan_hoi_s_m3']}s" if kpi["tb_phan_hoi_s_m3"] is not None else "—",
            "Đạt ≤ 5s" if kpi["dat_muc_tieu_m3"] else ("Cần tối ưu" if kpi["dat_muc_tieu_m3"] is False else "Chưa có mẫu"),
        )

        st.divider()
        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown("**Phân bố theo ngôn ngữ**")
            if kpi["theo_ngon_ngu"]:
                df_nn = pd.DataFrame(
                    [{"Ngôn ngữ": k, "Số lượt": v} for k, v in kpi["theo_ngon_ngu"].items()]
                )
                st.dataframe(df_nn, use_container_width=True, hide_index=True)
            else:
                st.info("Chưa có dữ liệu ngôn ngữ.")
        with col_b:
            st.markdown("**Top thủ tục được quan tâm**")
            if kpi["top_thu_tuc"]:
                df_top = pd.DataFrame(
                    [{"Thủ tục": ten, "Số lượt": sl} for ten, sl in kpi["top_thu_tuc"]]
                )
                st.dataframe(df_top, use_container_width=True, hide_index=True)
            else:
                st.info("Chưa có dữ liệu lượt tra cứu.")

        st.divider()
        bang_kpi_xuat = pd.DataFrame([
            {"Chỉ số": "K11 - Thủ tục đã duyệt", "Giá trị": f"{kpi['so_da_duyet']}/{kpi['tong_thu_tuc']} ({kpi['ty_le_duyet_k11']}%)"},
            {"Chỉ số": "Thủ tục chờ duyệt", "Giá trị": kpi["so_cho_duyet"]},
            {"Chỉ số": "Thủ tục bị từ chối / ẩn", "Giá trị": kpi["so_tu_choi"]},
            {"Chỉ số": "M1 - Tổng lượt tương tác không định danh", "Giá trị": kpi["tong_luot_tra_cuu_m1"]},
            {"Chỉ số": "M2 - Đánh giá Hiểu được", "Giá trị": kpi["so_hieu"]},
            {"Chỉ số": "M2 - Đánh giá Chưa hiểu", "Giá trị": kpi["so_chua_hieu"]},
            {"Chỉ số": "M2 - Lượt yêu cầu cán bộ / Messenger", "Giá trị": kpi["so_can_can_bo"]},
            {"Chỉ số": "M3 - Thời gian phản hồi trung bình (giây)", "Giá trị": kpi["tb_phan_hoi_s_m3"] if kpi["tb_phan_hoi_s_m3"] is not None else "N/A"},
        ])
        st.download_button(
            label="⬇️ Xuất báo cáo KPI tự động (CSV — KT12)",
            data=bang_kpi_xuat.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"bao_cao_KPI_LGB_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
            type="primary",
            use_container_width=True,
        )
