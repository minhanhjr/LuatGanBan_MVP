# -*- coding: utf-8 -*-
"""Module đo lường KPI tự động (KT12) và Nhật ký hệ thống không định danh (R6).

Tuyệt đối không lưu tên, SĐT, giọng nói hay nội dung câu hỏi cá nhân của người dân.
"""
from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from core.config import DATA

NHAT_KY_FILE = DATA / "nhat_ky_khong_dinh_danh.json"
PHAN_HOI_FILE = DATA / "phan_hoi.jsonl"
GIOI_HAN_BAN_GHI_NHAT_KY = 2000  # Giới hạn kích thước tệp bảo vệ ổ đĩa VPS 14 GB trống


def doc_nhat_ky(tep: Path | None = None) -> list[dict[str, Any]]:
    path = tep or NHAT_KY_FILE
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def ghi_nhat_ky_khong_dinh_danh(
    hanh_dong: str,
    ma_thu_tuc: str = "",
    ten_thu_tuc: str = "",
    ngon_ngu: str = "",
    ket_qua: str = "",
    thoi_gian_ms: int | None = None,
    tep: Path | None = None,
) -> dict[str, Any]:
    """Ghi một bản ghi hoạt động không định danh (atomic write, giữ tối đa 2000 dòng)."""
    path = tep or NHAT_KY_FILE
    now = datetime.now()
    ban_ghi: dict[str, Any] = {
        "thoi_gian": now.isoformat(timespec="seconds"),
        "ngay": now.strftime("%Y-%m-%d"),
        "hanh_dong": hanh_dong,
        "ma_thu_tuc": ma_thu_tuc or "",
        "ten_thu_tuc": ten_thu_tuc or "",
        "ngon_ngu": ngon_ngu or "",
        "ket_qua": ket_qua or "",
    }
    if thoi_gian_ms is not None:
        ban_ghi["thoi_gian_ms"] = int(max(0, thoi_gian_ms))

    logs = doc_nhat_ky(path)
    logs.append(ban_ghi)
    if len(logs) > GIOI_HAN_BAN_GHI_NHAT_KY:
        logs = logs[-GIOI_HAN_BAN_GHI_NHAT_KY:]

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return ban_ghi


def doc_phan_hoi(tep: Path | None = None) -> list[dict[str, Any]]:
    path = tep or PHAN_HOI_FILE
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def tinh_chi_so_kpi(
    ds_db: list[dict[str, Any]],
    phan_hoi_list: list[dict[str, Any]],
    nhat_ky_list: list[dict[str, Any]],
) -> dict[str, Any]:
    """Tổng hợp các chỉ số KPI cốt lõi của dự án Luật Gần Bản (KT12)."""
    tong_tt = len(ds_db)
    so_da_duyet = sum(1 for r in ds_db if r.get("trang_thai") == "da_duyet")
    so_cho_duyet = sum(1 for r in ds_db if r.get("trang_thai") == "cho_duyet")
    so_tu_choi = sum(1 for r in ds_db if r.get("trang_thai") == "tu_choi")
    ty_le_duyet_k11 = round((so_da_duyet / tong_tt) * 100.0, 1) if tong_tt > 0 else 0.0

    # Đánh giá hiểu / chưa hiểu (M2) & lượt chuyển cán bộ
    so_hieu = sum(1 for r in phan_hoi_list if r.get("loai") == "danh_gia_hieu")
    so_chua_hieu = sum(1 for r in phan_hoi_list if r.get("loai") == "danh_gia_chua_hieu")
    so_can_cb = sum(1 for r in phan_hoi_list if r.get("loai") == "can_can_bo")
    tong_danh_gia = so_hieu + so_chua_hieu
    ty_le_hieu = round((so_hieu / tong_danh_gia) * 100.0, 1) if tong_danh_gia > 0 else None
    ty_le_chua_hieu_m2 = round((so_chua_hieu / tong_danh_gia) * 100.0, 1) if tong_danh_gia > 0 else None

    # Lượt tra cứu & thời gian phản hồi (M1, M3)
    tra_cuu = [r for r in nhat_ky_list if r.get("hanh_dong") == "tra_cuu"]
    tong_luot_tra_cuu = len(tra_cuu) if tra_cuu else len(phan_hoi_list)
    latencies = [
        int(r["thoi_gian_ms"])
        for r in nhat_ky_list
        if isinstance(r.get("thoi_gian_ms"), (int, float)) and r["thoi_gian_ms"] >= 0
    ]
    tb_phan_hoi_s = round((sum(latencies) / len(latencies)) / 1000.0, 2) if latencies else None
    dat_muc_tieu_m3 = (tb_phan_hoi_s <= 5.0) if tb_phan_hoi_s is not None else None

    # Phân bố theo ngôn ngữ & top thủ tục
    nguon_thong_ke = tra_cuu if tra_cuu else phan_hoi_list
    theo_ngon_ngu = dict(Counter(r.get("ngon_ngu") or "khong_ro" for r in nguon_thong_ke))
    top_thu_tuc = Counter(
        (r.get("ten_thu_tuc") or r.get("ma_thu_tuc") or "").strip()
        for r in nguon_thong_ke
        if (r.get("ten_thu_tuc") or r.get("ma_thu_tuc") or "").strip()
    ).most_common(10)

    theo_ngay = Counter(
        (r.get("ngay") or "").strip()
        for r in nguon_thong_ke
        if (r.get("ngay") or "").strip()
    )

    return {
        "tong_thu_tuc": tong_tt,
        "so_da_duyet": so_da_duyet,
        "so_cho_duyet": so_cho_duyet,
        "so_tu_choi": so_tu_choi,
        "ty_le_duyet_k11": ty_le_duyet_k11,
        "tong_luot_tra_cuu_m1": tong_luot_tra_cuu,
        "tong_danh_gia": tong_danh_gia,
        "so_hieu": so_hieu,
        "so_chua_hieu": so_chua_hieu,
        "ty_le_hieu": ty_le_hieu,
        "ty_le_chua_hieu_m2": ty_le_chua_hieu_m2,
        "so_can_can_bo": so_can_cb,
        "tb_phan_hoi_s_m3": tb_phan_hoi_s,
        "dat_muc_tieu_m3": dat_muc_tieu_m3,
        "theo_ngon_ngu": theo_ngon_ngu,
        "top_thu_tuc": top_thu_tuc,
        "theo_ngay": dict(sorted(theo_ngay.items(), reverse=True)),
    }
