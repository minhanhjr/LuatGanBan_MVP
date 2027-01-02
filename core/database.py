# -*- coding: utf-8 -*-
"""Kết nối và truy vấn PostgreSQL an toàn (SEC-04, CT-01, SRS 9.55)."""
from __future__ import annotations

import json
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
        connect_timeout=5,
    )


# ==============================================================================
# 1. TẦNG NGƯỜI DÂN: CHẶN TRIỆT ĐỂ BÀI CHƯA DUYỆT TỪ CÂU LỆNH SQL (CT-01, SRS 9.55)
# ==============================================================================
def lay_danh_sach_thu_tuc_cho_nguoi_dan(tu_khoa: str = "") -> list[dict]:
    """Chỉ trả về thủ tục đã duyệt và không bị ẩn."""
    sql = """
        SELECT id, key, ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong,
               sdt_can_bo, nguoi_duyet, nguoi_tao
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
    khoa = str(ma_tt or "").strip()
    sql = """
        INSERT INTO thu_tuc_hanh_chinh
        (key, ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong,
         sdt_can_bo, trang_thai, nguoi_tao, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, 'cho_duyet', %s, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE
        SET ma_thu_tuc = EXCLUDED.ma_thu_tuc,
            ten_thu_tuc = EXCLUDED.ten_thu_tuc,
            noi_dung_tieng_viet = EXCLUDED.noi_dung_tieng_viet,
            noi_dung_tieng_hmong = EXCLUDED.noi_dung_tieng_hmong,
            sdt_can_bo = EXCLUDED.sdt_can_bo,
            trang_thai = 'cho_duyet',
            nguoi_tao = EXCLUDED.nguoi_tao,
            updated_at = CURRENT_TIMESTAMP;
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (khoa, khoa, ten_tt, nd_vi, nd_hmong, sdt_can_bo, nguoi_thuc_hien))
        conn.commit()
    finally:
        conn.close()


def can_bo_doi_ten_thu_tuc(ma_tt: str, ten_tt_moi: str, nguoi_thuc_hien: str = "can_bo") -> int:
    """Chỉ cập nhật tên thủ tục và chuyển sang chờ duyệt, KHÔNG ghi đè nội dung/SĐT hiện có."""
    sql = """
        UPDATE thu_tuc_hanh_chinh
        SET ten_thu_tuc = %s,
            trang_thai = 'cho_duyet',
            nguoi_tao = %s,
            updated_at = CURRENT_TIMESTAMP
        WHERE ma_thu_tuc = %s OR key = %s;
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (ten_tt_moi, nguoi_thuc_hien, ma_tt, ma_tt))
            updated = cur.rowcount
        conn.commit()
        return updated
    finally:
        conn.close()


def _chuan_hoa_danh_sach_chuoi(val) -> list[str]:
    if not val:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return []
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
        return [s]
    return [str(val).strip()]


def dong_bo_thu_tuc_tu_extract(danh_sach_tt: list[dict], nguoi_thuc_hien: str = "extract_tthc") -> int:
    """Đồng bộ danh sách thủ tục bóc tách từ Excel/PDF vào PostgreSQL ở trạng thái chờ duyệt (CT-01).

    Gộp các mục trùng `key` (ví dụ 1 thủ tục xuất hiện ở cả KHAI_SINH và KHAI_TU)
    rồi upsert theo ràng buộc duy nhất `UNIQUE (key)` trên bảng `thu_tuc_hanh_chinh`.
    """
    if not danh_sach_tt:
        return 0

    gop: dict[str, dict] = {}
    for item in danh_sach_tt:
        if not isinstance(item, dict):
            continue
        khoa = (item.get("key") or item.get("ma_thu_tuc") or "").strip()
        ma = (item.get("ma_thu_tuc") or khoa).strip()
        ten = (item.get("ten") or item.get("ten_thu_tuc") or "").strip()
        if not khoa or not ten:
            continue
        nhom_moi = _chuan_hoa_danh_sach_chuoi(item.get("nhom"))
        if khoa in gop:
            for n in nhom_moi:
                if n not in gop[khoa]["nhom"]:
                    gop[khoa]["nhom"].append(n)
            if not gop[khoa]["noi_dung_tieng_viet"] and item.get("noi_dung_tieng_viet"):
                gop[khoa]["noi_dung_tieng_viet"] = str(item.get("noi_dung_tieng_viet") or "").strip()
            continue

        nd_vi = str(item.get("noi_dung_tieng_viet") or "").strip()
        sec_list = _chuan_hoa_danh_sach_chuoi(item.get("sections"))
        try:
            so_ky_tu = int(item.get("so_ky_tu") or len(nd_vi))
        except (TypeError, ValueError):
            so_ky_tu = len(nd_vi)

        gop[khoa] = {
            "key": khoa,
            "ma_thu_tuc": ma,
            "ten": ten,
            "nhom": nhom_moi,
            "linh_vuc": str(item.get("linh_vuc") or "").strip(),
            "cap_thuc_hien": str(item.get("cap_thuc_hien") or "").strip(),
            "doi_tuong": str(item.get("doi_tuong") or "").strip(),
            "co_quan_thuc_hien": str(item.get("co_quan_thuc_hien") or "").strip(),
            "pdf": str(item.get("pdf") or "").strip(),
            "raw_txt": str(item.get("raw_txt") or "").strip(),
            "sections": sec_list,
            "so_ky_tu": so_ky_tu,
            "noi_dung_tieng_viet": nd_vi,
        }

    if not gop:
        return 0

    sql = """
        INSERT INTO thu_tuc_hanh_chinh
        (key, ma_thu_tuc, ten_thu_tuc, nhom, linh_vuc, cap_thuc_hien, doi_tuong,
         co_quan_thuc_hien, pdf, raw_txt, sections, so_ky_tu,
         noi_dung_tieng_viet, noi_dung_tieng_hmong, sdt_can_bo,
         trang_thai, nguoi_tao, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                'cho_duyet', %s, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE
        SET ma_thu_tuc = EXCLUDED.ma_thu_tuc,
            ten_thu_tuc = EXCLUDED.ten_thu_tuc,
            nhom = CASE
                WHEN EXCLUDED.nhom <> '[]' THEN EXCLUDED.nhom
                ELSE thu_tuc_hanh_chinh.nhom
            END,
            linh_vuc = CASE
                WHEN COALESCE(EXCLUDED.linh_vuc, '') <> '' THEN EXCLUDED.linh_vuc
                ELSE thu_tuc_hanh_chinh.linh_vuc
            END,
            cap_thuc_hien = CASE
                WHEN COALESCE(EXCLUDED.cap_thuc_hien, '') <> '' THEN EXCLUDED.cap_thuc_hien
                ELSE thu_tuc_hanh_chinh.cap_thuc_hien
            END,
            doi_tuong = CASE
                WHEN COALESCE(EXCLUDED.doi_tuong, '') <> '' THEN EXCLUDED.doi_tuong
                ELSE thu_tuc_hanh_chinh.doi_tuong
            END,
            co_quan_thuc_hien = CASE
                WHEN COALESCE(EXCLUDED.co_quan_thuc_hien, '') <> '' THEN EXCLUDED.co_quan_thuc_hien
                ELSE thu_tuc_hanh_chinh.co_quan_thuc_hien
            END,
            pdf = CASE
                WHEN COALESCE(EXCLUDED.pdf, '') <> '' THEN EXCLUDED.pdf
                ELSE thu_tuc_hanh_chinh.pdf
            END,
            raw_txt = CASE
                WHEN COALESCE(EXCLUDED.raw_txt, '') <> '' THEN EXCLUDED.raw_txt
                ELSE thu_tuc_hanh_chinh.raw_txt
            END,
            sections = CASE
                WHEN EXCLUDED.sections <> '[]' THEN EXCLUDED.sections
                ELSE thu_tuc_hanh_chinh.sections
            END,
            so_ky_tu = CASE
                WHEN EXCLUDED.so_ky_tu > 0 THEN EXCLUDED.so_ky_tu
                ELSE thu_tuc_hanh_chinh.so_ky_tu
            END,
            noi_dung_tieng_viet = CASE
                WHEN COALESCE(EXCLUDED.noi_dung_tieng_viet, '') <> '' THEN EXCLUDED.noi_dung_tieng_viet
                ELSE thu_tuc_hanh_chinh.noi_dung_tieng_viet
            END,
            trang_thai = 'cho_duyet',
            nguoi_tao = EXCLUDED.nguoi_tao,
            updated_at = CURRENT_TIMESTAMP;
    """
    conn = get_db_connection()
    count = 0
    try:
        with conn.cursor() as cur:
            for item in gop.values():
                cur.execute(
                    sql,
                    (
                        item["key"],
                        item["ma_thu_tuc"],
                        item["ten"],
                        json.dumps(item["nhom"], ensure_ascii=False),
                        item["linh_vuc"],
                        item["cap_thuc_hien"],
                        item["doi_tuong"],
                        item["co_quan_thuc_hien"],
                        item["pdf"],
                        item["raw_txt"],
                        json.dumps(item["sections"], ensure_ascii=False),
                        item["so_ky_tu"],
                        item["noi_dung_tieng_viet"],
                        "",
                        "",
                        nguoi_thuc_hien,
                    ),
                )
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
        SELECT id, key, ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong,
               sdt_can_bo, trang_thai, nguoi_tao, nguoi_duyet, ngay_duyet, updated_at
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
        SET trang_thai = %s::trang_thai_duyet,
            nguoi_duyet = %s,
            ly_do_tu_choi = %s,
            ngay_duyet = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE ma_thu_tuc = %s OR key = %s;
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (trang_thai_moi, nguoi_duyet, ly_do, ma_tt, ma_tt))
        conn.commit()
    finally:
        conn.close()
