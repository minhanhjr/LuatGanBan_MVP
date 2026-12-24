# -*- coding: utf-8 -*-
"""Kết nối và truy vấn PostgreSQL an toàn (SEC-04, CT-01, SRS 9.55)."""
from __future__ import annotations

import os
import psycopg2
from psycopg2.extras import RealDictCursor

DB_HOST = os.getenv("DB_HOST", "postgres")
DB_NAME = os.getenv("POSTGRES_DB", "luatganban_db")
DB_USER = os.getenv("POSTGRES_USER", "lgb_admin")
DB_PASS = os.getenv("POSTGRES_PASSWORD", "lgb_password_2026")
DB_PORT = os.getenv("DB_PORT", "5432")


def _get_db_password() -> str:
    return os.getenv("POSTGRES_PASSWORD", DB_PASS)


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", DB_HOST),
        database=os.getenv("POSTGRES_DB", DB_NAME),
        user=os.getenv("POSTGRES_USER", DB_USER),
        password=_get_db_password(),
        port=os.getenv("DB_PORT", DB_PORT),
    )


# ==============================================================================
# 1. TẦNG NGƯỜI DÂN: CHẶN TRIỆT ĐỂ BÀI CHƯA DUYỆT TỪ CÂU LỆNH SQL (CT-01, SRS 9.55)
# ==============================================================================
def lay_danh_sach_thu_tuc_cho_nguoi_dan(tu_khoa: str = "") -> list[dict]:
    """Chỉ trả về thủ tục đã duyệt và không bị ẩn."""
    sql = """
        SELECT id, ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong, sdt_can_bo
        FROM thu_tuc_hanh_chinh
        WHERE trang_thai = 'da_duyet'
          AND COALESCE(an, FALSE) = FALSE
    """
    params: list[str] = []
    kw = (tu_khoa or "").strip()
    if kw:
        sql += " AND (ten_thu_tuc ILIKE %s OR ma_thu_tuc ILIKE %s OR noi_dung_tieng_viet ILIKE %s)"
        like = f"%{kw}%"
        params.extend([like, like, like])

    sql += " ORDER BY id ASC;"

    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def lay_tat_ca_thu_tuc() -> list[dict]:
    """Lấy toàn bộ danh sách thủ tục trong DB cho trang Quản trị (đóng kết nối an toàn)."""
    sql = "SELECT * FROM thu_tuc_hanh_chinh ORDER BY id DESC;"
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


# ==============================================================================
# 2. TẦNG CÁN BỘ: LƯU VĨNH VIỄN VÀO POSTGRESQL (CT-01, FR-FUT-01)
# ==============================================================================
def can_bo_cap_nhat_thu_tuc(ma_tt, ten_tt, nd_vi, nd_hmong, sdt_can_bo, nguoi_thuc_hien="can_bo"):
    sql = """
        INSERT INTO thu_tuc_hanh_chinh
        (ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong, sdt_can_bo, trang_thai, nguoi_tao)
        VALUES (%s, %s, %s, %s, %s, 'cho_duyet', %s)
        ON CONFLICT (ma_thu_tuc) DO UPDATE
        SET ten_thu_tuc = EXCLUDED.ten_thu_tuc,
            noi_dung_tieng_viet = EXCLUDED.noi_dung_tieng_viet,
            noi_dung_tieng_hmong = EXCLUDED.noi_dung_tieng_hmong,
            sdt_can_bo = EXCLUDED.sdt_can_bo,
            trang_thai = 'cho_duyet',
            nguoi_tao = EXCLUDED.nguoi_tao;
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (ma_tt, ten_tt, nd_vi, nd_hmong, sdt_can_bo, nguoi_thuc_hien))
        conn.commit()
    finally:
        conn.close()


def can_bo_doi_ten_thu_tuc(ma_tt: str, ten_tt_moi: str, nguoi_thuc_hien: str = "can_bo") -> int:
    """Chỉ cập nhật tên thủ tục và chuyển sang chờ duyệt, KHÔNG ghi đè nội dung/SĐT hiện có."""
    sql = """
        UPDATE thu_tuc_hanh_chinh
        SET ten_thu_tuc = %s,
            trang_thai = 'cho_duyet',
            nguoi_tao = %s
        WHERE ma_thu_tuc = %s;
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (ten_tt_moi, nguoi_thuc_hien, ma_tt))
            updated = cur.rowcount
        conn.commit()
        return updated
    finally:
        conn.close()


def dong_bo_thu_tuc_tu_extract(danh_sach_tt: list[dict], nguoi_thuc_hien: str = "extract_tthc") -> int:
    """Đồng bộ danh sách thủ tục bóc tách từ Excel/PDF vào PostgreSQL ở trạng thái chờ duyệt (CT-01)."""
    if not danh_sach_tt:
        return 0
    sql = """
        INSERT INTO thu_tuc_hanh_chinh
        (ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong, sdt_can_bo, trang_thai, nguoi_tao)
        VALUES (%s, %s, %s, %s, %s, 'cho_duyet', %s)
        ON CONFLICT (ma_thu_tuc) DO UPDATE
        SET ten_thu_tuc = EXCLUDED.ten_thu_tuc,
            noi_dung_tieng_viet = CASE
                WHEN COALESCE(EXCLUDED.noi_dung_tieng_viet, '') <> '' THEN EXCLUDED.noi_dung_tieng_viet
                ELSE thu_tuc_hanh_chinh.noi_dung_tieng_viet
            END,
            trang_thai = 'cho_duyet',
            nguoi_tao = EXCLUDED.nguoi_tao;
    """
    conn = get_db_connection()
    count = 0
    try:
        with conn.cursor() as cur:
            for item in danh_sach_tt:
                ma = (item.get("ma_thu_tuc") or item.get("key") or "").strip()
                ten = (item.get("ten") or item.get("ten_thu_tuc") or "").strip()
                nd_vi = (item.get("noi_dung_tieng_viet") or "").strip()
                if not ma or not ten:
                    continue
                cur.execute(sql, (ma, ten, nd_vi, "", "", nguoi_thuc_hien))
                count += 1
        conn.commit()
        return count
    finally:
        conn.close()


# ==============================================================================
# 3. TẦNG QUẢN TRỊ VIÊN: BẢNG ĐIỀU KHIỂN PHÊ DUYỆT BÀI
# ==============================================================================
def admin_lay_danh_sach_theo_trang_thai(trang_thai="cho_duyet") -> list[dict]:
    sql = """
        SELECT id, ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong,
               sdt_can_bo, trang_thai, nguoi_tao, updated_at
        FROM thu_tuc_hanh_chinh
        WHERE trang_thai = %s::trang_thai_duyet
        ORDER BY updated_at DESC;
    """
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (trang_thai,))
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def admin_duyet_hoac_tu_choi(ma_tt, trang_thai_moi, nguoi_duyet="admin", ly_do=""):
    sql = """
        UPDATE thu_tuc_hanh_chinh
        SET trang_thai = %s::trang_thai_duyet, nguoi_duyet = %s, ly_do_tu_choi = %s
        WHERE ma_thu_tuc = %s;
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (trang_thai_moi, nguoi_duyet, ly_do, ma_tt))
        conn.commit()
    finally:
        conn.close()
