# -*- coding: utf-8 -*-
"""Phân quyền hệ thống & nhật ký không định danh — CHỈ quản trị viên vào được."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import auth

if not auth.la_admin():
    st.error("Trang này chỉ dành cho quản trị viên.")
    st.stop()

toi = auth.nguoi_dang_nhap()
st.title("👥 Phân quyền")
st.caption("Chỉ quản trị viên thấy trang này. Quản lý tài khoản, phân quyền từng vai trò (Admin, Cán bộ, Giảng viên, CTV ngôn ngữ) và theo dõi nhật ký không định danh.")

users = auth.doc_users()

# Cảnh báo mật khẩu mặc định còn nguyên
con_mac_dinh = [t for t, mk, _, _ in auth.MAC_DINH
                if t in users and auth.bam(mk, users[t]["muoi"]) == users[t]["bam"]]
if con_mac_dinh:
    st.warning(
        "Các tài khoản sau vẫn dùng **mật khẩu khởi tạo**: "
        + ", ".join(f"`{t}`" for t in con_mac_dinh)
        + ". Đổi trước khi đưa máy ra khỏi phòng làm việc. "
          "Hệ thống này chỉ nên chạy trong mạng nội bộ của xã.", icon="🔑")

tab_ds, tab_them, tab_quyen, tab_log = st.tabs(
    ["📋 Danh sách", "➕ Tạo tài khoản", "🔐 Bảng quyền", "📜 Nhật ký không định danh"])

DS_VAI_TRO = list(auth.VAI_TRO.keys())  # ["admin", "can_bo", "giang_vien", "ctv"]

# ============================================================ DANH SÁCH
with tab_ds:
    rows = []
    for t, u in users.items():
        q = auth.quyen_cua(u)
        rows.append({
            "Tài khoản": t,
            "Mô tả": u.get("mo_ta", ""),
            "Vai trò": auth.nhan_vai_tro(u.get("vai_tro", "can_bo")),
            "Số quyền": f"{len(q)}/{len(auth.QUYEN)}",
            "Hoạt động": "✅" if u.get("kich_hoat", True) else "⛔",
            "Đăng nhập cuối": (u.get("dang_nhap_cuoi") or "—").replace("T", " "),
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("Sửa một tài khoản")
    chon = st.selectbox("Chọn tài khoản", list(users.keys()),
                        format_func=lambda t: f"{t} — {users[t].get('mo_ta','')}")
    u = users[chon]
    la_chinh_minh = chon == toi["ten_dang_nhap"]

    with st.form("sua_tk"):
        mo_ta = st.text_input("Mô tả (họ tên, đơn vị công tác...)", u.get("mo_ta", ""))
        c1, c2 = st.columns(2)
        vt_hien_tai = u.get("vai_tro") if u.get("vai_tro") in DS_VAI_TRO else "can_bo"
        vai_tro = c1.selectbox(
            "Vai trò hệ thống",
            DS_VAI_TRO,
            index=DS_VAI_TRO.index(vt_hien_tai),
            format_func=auth.nhan_vai_tro,
        )
        kich_hoat = c2.checkbox("Cho phép đăng nhập", value=u.get("kich_hoat", True))

        st.markdown("**Quyền trên trang Quản trị kho**")
        if vai_tro == "admin":
            st.caption("Quản trị viên luôn có đủ 5 quyền, không cần tick.")
        chon_quyen = []
        for q, nhan in auth.QUYEN.items():
            if st.checkbox(nhan, value=q in (u.get("quyen") or []), key=f"q_{chon}_{q}"):
                chon_quyen.append(q)

        if st.form_submit_button("💾 Lưu", type="primary", use_container_width=True):
            if la_chinh_minh and (vai_tro != "admin" or not kich_hoat):
                st.error("Không thể tự hạ quyền hoặc tự khoá tài khoản đang đăng nhập.")
            else:
                ok, msg = auth.cap_nhat_quyen(chon, chon_quyen, vai_tro=vai_tro,
                                              mo_ta=mo_ta, kich_hoat=kich_hoat)
                (st.success if ok else st.error)(msg)
                if ok:
                    st.rerun()

    st.markdown("**Đặt lại mật khẩu**")
    with st.form("doi_mk"):
        mk1 = st.text_input("Mật khẩu mới", type="password")
        mk2 = st.text_input("Nhập lại", type="password")
        if st.form_submit_button("🔑 Đổi mật khẩu", use_container_width=True):
            if mk1 != mk2:
                st.error("Hai ô mật khẩu không giống nhau.")
            else:
                ok, msg = auth.doi_mat_khau(chon, mk1)
                (st.success if ok else st.error)(msg)

    with st.expander("🗑️ Xoá tài khoản này"):
        st.caption("Không thể xoá tài khoản đang đăng nhập, cũng không thể xoá "
                   "quản trị viên cuối cùng.")
        xac_nhan = st.text_input(f"Gõ `{chon}` để xác nhận", key="xn_xoa")
        if st.button("Xoá vĩnh viễn", disabled=(xac_nhan != chon or la_chinh_minh)):
            ok, msg = auth.xoa_user(chon)
            (st.success if ok else st.error)(msg)
            if ok:
                st.rerun()

# ========================================================= TẠO TÀI KHOẢN
with tab_them:
    with st.form("tao_tk", clear_on_submit=True):
        c1, c2 = st.columns(2)
        ten_moi = c1.text_input("Tên đăng nhập", placeholder="APAG_ten")
        mk_moi = c2.text_input("Mật khẩu", type="password")
        mo_ta_moi = st.text_input("Mô tả (họ tên, đơn vị công tác...)")
        vai_tro_moi = st.selectbox(
            "Vai trò hệ thống",
            DS_VAI_TRO,
            index=1,  # Mặc định chọn Cán bộ
            format_func=auth.nhan_vai_tro,
        )
        st.markdown("**Quyền** (mặc định cấp đủ 5 quyền)")
        q_moi = [q for q, nhan in auth.QUYEN.items()
                 if st.checkbox(nhan, value=True, key=f"new_{q}")]
        if st.form_submit_button("➕ Tạo tài khoản", type="primary",
                                 use_container_width=True):
            ok, msg = auth.tao_user(ten_moi, mk_moi, vai_tro_moi, mo_ta_moi, q_moi)
            (st.success if ok else st.error)(msg)
            if ok:
                st.rerun()

# =========================================================== BẢNG QUYỀN
with tab_quyen:
    st.caption("Ai đang có quyền gì. Sửa ở tab **Danh sách**.")
    bang = []
    for t, u in users.items():
        q = auth.quyen_cua(u)
        bang.append({
            "Tài khoản": t,
            "Vai trò": auth.nhan_vai_tro(u.get("vai_tro", "can_bo")),
            **{nhan: ("✅" if k in q else "—") for k, nhan in auth.QUYEN.items()},
        })
    st.dataframe(pd.DataFrame(bang), use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("**Ý nghĩa từng quyền**")
    for k, nhan in auth.QUYEN.items():
        st.markdown(f"- `{k}` — {nhan}")

    st.divider()
    st.caption("Mật khẩu được băm bằng PBKDF2-HMAC-SHA256, 200.000 vòng, muối riêng "
               "cho từng tài khoản. File tài khoản nằm trong vùng lưu trữ bền vững "
               "`data/cache/ben_vung/users.json` (ngoài Git).")
    with st.expander("⚠️ Khôi phục tài khoản khởi tạo (ghi đè toàn bộ)"):
        st.warning("Thao tác này sẽ ghi đè toàn bộ danh sách tài khoản hiện tại về trạng thái mặc định ban đầu.")
        xn_kp = st.text_input("Gõ `KHOI_PHUC` để xác nhận", key="xn_khoi_phuc_mac_dinh")
        if st.button("Xác nhận khôi phục tài khoản khởi tạo", disabled=(xn_kp.strip() != "KHOI_PHUC")):
            auth.khoi_tao_mac_dinh(ghi_de=True)
            st.success("Đã khôi phục. Hãy đăng xuất rồi đăng nhập lại.")

# =========================================================== NHẬT KÝ KHÔNG ĐỊNH DANH
with tab_log:
    st.subheader("📜 Nhật ký hệ thống không định danh")
    st.caption("Ghi nhận các yêu cầu tra cứu và thao tác trên hệ thống nhằm phục vụ cải thiện chất lượng dịch vụ mà tuyệt đối không lưu giữ danh tính hay thông tin cá nhân của người dân.")

    try:
        from core.kpi import doc_nhat_ky
        logs = doc_nhat_ky()
        if logs:
            st.dataframe(pd.DataFrame(logs), use_container_width=True, hide_index=True)
        else:
            st.info("Hệ thống chưa ghi nhận lịch sử tra cứu nào hoặc tệp nhật ký trống.")
    except Exception:
        st.info("Nhật ký không định danh đang hoạt động ở chế độ bảo mật riêng tư.")
