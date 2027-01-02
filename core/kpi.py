# -*- coding: utf-8 -*-
"""Module đo lường KPI tự động (KT12) và Nhật ký hệ thống không định danh (R6).

Lưu trữ trong vùng bền vững `data/cache/ben_vung/` (gắn volume Docker) để
không bị mất dữ liệu khi dựng lại container. Tuyệt đối không lưu tên, SĐT,
giọng nói hay nội dung câu hỏi cá nhân của người dân.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import threading
from typing import Any

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

from core.config import BEN_VUNG, DATA, di_chuyen_tu_ban_cu

_DEFAULT_NHAT_KY = BEN_VUNG / "nhat_ky_khong_dinh_danh.json"
_LEGACY_NHAT_KY = DATA / "nhat_ky_khong_dinh_danh.json"
_DEFAULT_PHAN_HOI = BEN_VUNG / "phan_hoi.jsonl"
_LEGACY_PHAN_HOI = DATA / "phan_hoi.jsonl"

NHAT_KY_FILE = _DEFAULT_NHAT_KY
PHAN_HOI_FILE = _DEFAULT_PHAN_HOI
GIOI_HAN_BAN_GHI_NHAT_KY = 2000  # Giới hạn kích thước tệp bảo vệ ổ đĩa VPS

_KPI_IO_LOCK = threading.Lock()


@contextmanager
def _khoa_tep(duong_dan: Path):
    with _KPI_IO_LOCK:
        duong_dan.parent.mkdir(parents=True, exist_ok=True)
        if fcntl is None:
            yield
            return
        lock_path = duong_dan.with_suffix(".lock")
        with lock_path.open("a+", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _dam_bao_di_chuyen(path: Path, default_path: Path, legacy_path: Path) -> None:
    if path == default_path:
        di_chuyen_tu_ban_cu(path, legacy_path)


def doc_nhat_ky(tep: Path | None = None) -> list[dict[str, Any]]:
    path = tep or NHAT_KY_FILE
    _dam_bao_di_chuyen(path, _DEFAULT_NHAT_KY, _LEGACY_NHAT_KY)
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
    """Ghi một bản ghi hoạt động không định danh (khóa tệp + atomic write, giữ tối đa 2000 dòng)."""
    path = tep or NHAT_KY_FILE
    _dam_bao_di_chuyen(path, _DEFAULT_NHAT_KY, _LEGACY_NHAT_KY)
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

    with _khoa_tep(path):
        logs = doc_nhat_ky(path)
        logs.append(ban_ghi)
        if len(logs) > GIOI_HAN_BAN_GHI_NHAT_KY:
            logs = logs[-GIOI_HAN_BAN_GHI_NHAT_KY:]

        tep_tam: Path | None = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                    prefix=".nhatky_", suffix=".tmp", delete=False) as tf:
                tep_tam = Path(tf.name)
                json.dump(logs, tf, ensure_ascii=False, indent=2)
                tf.flush()
                os.fsync(tf.fileno())
            os.replace(tep_tam, path)
            tep_tam = None
        finally:
            if tep_tam is not None:
                tep_tam.unlink(missing_ok=True)
    return ban_ghi


def ghi_phan_hoi_khong_dinh_danh(
    ban_ghi: dict[str, Any],
    tep: Path | None = None,
) -> dict[str, Any]:
    """Ghi nối 1 dòng JSONL phản hồi không định danh vào vùng bền vững (có khóa tệp)."""
    path = tep or PHAN_HOI_FILE
    _dam_bao_di_chuyen(path, _DEFAULT_PHAN_HOI, _LEGACY_PHAN_HOI)
    dong = json.dumps(ban_ghi, ensure_ascii=False) + "\n"
    with _khoa_tep(path):
        with path.open("a", encoding="utf-8") as f:
            f.write(dong)
            f.flush()
            os.fsync(f.fileno())
    return ban_ghi


def doc_phan_hoi(tep: Path | None = None) -> list[dict[str, Any]]:
    path = tep or PHAN_HOI_FILE
    _dam_bao_di_chuyen(path, _DEFAULT_PHAN_HOI, _LEGACY_PHAN_HOI)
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
