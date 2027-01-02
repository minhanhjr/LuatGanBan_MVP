# -*- coding: utf-8 -*-
"""Nạp dữ liệu thủ tục hành chính từ JSON vào PostgreSQL (đã sửa đường dẫn & ghi log lỗi rõ ràng)."""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import psycopg2

ROOT_DIR = Path(__file__).resolve().parent


def _resolve_data_dir() -> Path:
    env_dir = (os.getenv("LGB_DATA_DIR") or "").strip()
    if env_dir:
        return Path(env_dir)
    local_data = ROOT_DIR / "data"
    if local_data.exists():
        return local_data
    return Path("/app/data")


def run_migration() -> tuple[int, int]:
    data_dir = _resolve_data_dir()
    files = glob.glob(str(data_dir / "tthc" / "**" / "*.json"), recursive=True)
    if not files:
        files = glob.glob(str(data_dir / "**" / "*.json"), recursive=True)

    print(f"📂 Đã tìm thấy {len(files)} file JSON trong {data_dir}")

    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "postgres"),
        database=os.getenv("POSTGRES_DB", "luatganban_db"),
        user=os.getenv("POSTGRES_USER", "lgb_admin"),
        password=os.getenv("POSTGRES_PASSWORD", "lgb_password_2026"),
        port=os.getenv("DB_PORT", "5432"),
    )
    cur = conn.cursor()

    count = 0
    errors = 0
    try:
        for fpath in files:
            # Bỏ qua các file hệ thống không phải thủ tục
            fname = os.path.basename(fpath)
            if fname in {"users.json", "manifest.json", "kho_ghi_de.json", "nhat_ky_khong_dinh_danh.json", "sections.json"}:
                continue
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    item = json.load(f)

                records = item if isinstance(item, list) else ([item] if isinstance(item, dict) else [])
                for idx, row in enumerate(records, 1):
                    if not isinstance(row, dict):
                        continue
                    ma_dir = os.path.basename(os.path.dirname(fpath))
                    ma = row.get("ma_thu_tuc") or row.get("code") or row.get("id") or (ma_dir if len(records) == 1 else f"TT-{idx:04d}")
                    ten = row.get("ten_thu_tuc") or row.get("tieu_de") or row.get("ten") or row.get("title") or f"Thủ tục {ma}"
                    nd_vi = row.get("noi_dung_tieng_viet") or row.get("noi_dung") or row.get("content") or ""
                    if isinstance(nd_vi, (list, dict)):
                        nd_vi = json.dumps(nd_vi, ensure_ascii=False)
                    nd_hm = row.get("noi_dung_tieng_hmong") or row.get("noi_dung_hmong") or row.get("hmong") or ""
                    if isinstance(nd_hm, (list, dict)):
                        nd_hm = json.dumps(nd_hm, ensure_ascii=False)
                    sdt = row.get("sdt_can_bo") or row.get("sdt") or ""

                    if ma and (ten or nd_vi):
                        cur.execute(
                            """
                            INSERT INTO thu_tuc_hanh_chinh (key, ma_thu_tuc, ten_thu_tuc, noi_dung_tieng_viet, noi_dung_tieng_hmong, sdt_can_bo, trang_thai, nguoi_tao, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, 'da_duyet', 'system_migration', CURRENT_TIMESTAMP)
                            ON CONFLICT (key) DO UPDATE
                            SET ma_thu_tuc = EXCLUDED.ma_thu_tuc,
                                ten_thu_tuc = EXCLUDED.ten_thu_tuc,
                                noi_dung_tieng_viet = EXCLUDED.noi_dung_tieng_viet,
                                noi_dung_tieng_hmong = EXCLUDED.noi_dung_tieng_hmong,
                                sdt_can_bo = EXCLUDED.sdt_can_bo,
                                trang_thai = 'da_duyet',
                                updated_at = CURRENT_TIMESTAMP;
                            """,
                            (ma, ma, ten, nd_vi, nd_hm, sdt),
                        )
                        count += 1
            except Exception as exc:
                errors += 1
                print(f"⚠️ Bỏ qua tệp lỗi {fpath}: {exc}")

        conn.commit()
        print(f"🎉 MIGRATION HOÀN TẤT: nạp thành công {count} bản ghi, lỗi {errors} tệp.")
        return count, errors
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    run_migration()
