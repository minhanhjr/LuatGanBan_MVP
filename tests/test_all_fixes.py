# -*- coding: utf-8 -*-
"""Bộ kiểm thử tự động xác minh toàn bộ 12 hạng mục sửa lỗi & KT12 (Luật Gần Bản)."""
from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _ensure_psycopg2_stub():
    if "psycopg2" in sys.modules:
        return
    try:
        import psycopg2  # noqa: F401
        return
    except ImportError:
        pass
    pg = types.ModuleType("psycopg2")
    pg.connect = mock.MagicMock()
    extras = types.ModuleType("psycopg2.extras")
    extras.RealDictCursor = object
    pg.extras = extras
    sys.modules["psycopg2"] = pg
    sys.modules["psycopg2.extras"] = extras


_ensure_psycopg2_stub()

from core import auth, database, kb, kpi  # noqa: E402


class TestAll12Fixes(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_users_file = auth.USERS_FILE
        auth.USERS_FILE = Path(self._tmpdir.name) / "users.json"
        auth.khoi_tao_mac_dinh(ghi_de=True)
        auth.tao_user("canbo_a", "1234", "can_bo", quyen=["kho_thu_tuc", "cau_tra_loi"])

    def tearDown(self):
        auth.USERS_FILE = self._orig_users_file
        self._tmpdir.cleanup()

    # #1: Đổi tên thủ tục không xóa nội dung cũ
    def test_01_doi_ten_thu_tuc_khong_xoa_noi_dung(self):
        fake_cur = mock.MagicMock()
        fake_cur.rowcount = 1
        fake_conn = mock.MagicMock()
        fake_conn.cursor.return_value.__enter__.return_value = fake_cur

        with mock.patch.object(database, "get_db_connection", return_value=fake_conn):
            updated = database.can_bo_doi_ten_thu_tuc("TT01", "Tên mới", "canbo_a")

        self.assertEqual(updated, 1)
        sql = fake_cur.execute.call_args[0][0]
        self.assertIn("UPDATE thu_tuc_hanh_chinh", sql)
        self.assertIn("ten_thu_tuc = %s", sql)
        self.assertNotIn("noi_dung_tieng_viet", sql)
        self.assertNotIn("noi_dung_tieng_hmong", sql)
        fake_conn.commit.assert_called_once()
        fake_conn.close.assert_called_once()

        qt_src = (REPO_ROOT / "giao_dien" / "quan_tri.py").read_text(encoding="utf-8")
        self.assertIn("can_bo_doi_ten_thu_tuc(", qt_src)
        self.assertNotIn('nd_vi="Cán bộ đã đổi tên thủ tục"', qt_src)

    # #2: SEC-04 / CT-01
    def test_02_sec04_chan_bai_chua_duyet(self):
        fake_cur = mock.MagicMock()
        fake_cur.fetchall.return_value = []
        fake_conn = mock.MagicMock()
        fake_conn.cursor.return_value.__enter__.return_value = fake_cur

        with mock.patch.object(database, "get_db_connection", return_value=fake_conn):
            database.lay_danh_sach_thu_tuc_cho_nguoi_dan("khai sinh")

        sql = fake_cur.execute.call_args[0][0]
        self.assertIn("trang_thai = 'da_duyet'", sql)
        self.assertIn("AND COALESCE(an, FALSE) = FALSE", sql)
        self.assertNotIn("OR an = FALSE", sql)
        fake_conn.close.assert_called_once()

        cd_src = (REPO_ROOT / "giao_dien" / "cong_dan.py").read_text(encoding="utf-8")
        self.assertNotIn("OR an = FALSE", cd_src)
        self.assertIn("LGB_CHI_HIEN_DA_DUYET", cd_src)

    # #3: SEC-03 thu hồi phiên tức thì (giữ nguyên mật khẩu hiện có)
    def test_03_sec03_thu_hoi_phien_tuc_thi(self):
        self.assertTrue(hasattr(auth, "MAC_DINH"))
        user = auth.kiem_tra_dang_nhap("canbo_a", "1234")
        self.assertIsNotNone(user)
        session = {"nguoi_dung": dict(user)}

        auth.cap_nhat_quyen("canbo_a", ["kho_thu_tuc"])
        synced = auth._dong_bo_phien(session)
        self.assertEqual(synced["quyen"], ["kho_thu_tuc"])

        auth.cap_nhat_quyen("canbo_a", ["kho_thu_tuc"], kich_hoat=False)
        self.assertIsNone(auth._dong_bo_phien(session))
        self.assertNotIn("nguoi_dung", session)

    # #4: Duyệt/gỡ bài xóa cache & không cắt cứng 10 bài
    def test_04_duyet_bai_xoa_cache_va_bo_cat_10_bai(self):
        qt_src = (REPO_ROOT / "giao_dien" / "quan_tri.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(qt_src.count("kb.reload_kb()"), 4)
        self.assertNotIn("ds_da_duyet[:10]", qt_src)

    # #5: extract_tthc.py đồng bộ vào PostgreSQL ở trạng thái cho_duyet
    def test_05_extract_dong_bo_postgresql(self):
        ext_src = (REPO_ROOT / "tools" / "extract_tthc.py").read_text(encoding="utf-8")
        self.assertIn("dong_bo_thu_tuc_tu_extract", ext_src)

        fake_cur = mock.MagicMock()
        fake_conn = mock.MagicMock()
        fake_conn.cursor.return_value.__enter__.return_value = fake_cur
        with mock.patch.object(database, "get_db_connection", return_value=fake_conn):
            n = database.dong_bo_thu_tuc_tu_extract([
                {"ma_thu_tuc": "TT99", "ten": "Thủ tục mới", "noi_dung_tieng_viet": "Nội dung"}
            ])
        self.assertEqual(n, 1)
        sql = fake_cur.execute.call_args[0][0]
        self.assertIn("'cho_duyet'", sql)
        fake_conn.commit.assert_called_once()
        fake_conn.close.assert_called_once()

    # #6: docker-compose.yml chuẩn VPS AlmaLinux 9
    def test_06_docker_compose_chuan_vps(self):
        dc = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("postgres:16-alpine", dc)
        self.assertIn("127.0.0.1:8501:8501", dc)
        self.assertIn('max-size: "10m"', dc)
        self.assertIn('max-file: "3"', dc)
        self.assertIn("memory: 512M", dc)
        self.assertIn("memory: 1536M", dc)

    # #7 & #10: Bảng KPI tự động (KT12) & Nhật ký không định danh
    def test_07_10_kpi_va_nhat_ky_khong_dinh_danh(self):
        tmp_log = Path(self._tmpdir.name) / "nhat_ky_khong_dinh_danh.json"
        kpi.ghi_nhat_ky_khong_dinh_danh("tra_cuu", "TT01", "Khai sinh", "mong", "ok", thoi_gian_ms=1800, tep=tmp_log)
        kpi.ghi_nhat_ky_khong_dinh_danh("tra_cuu", "TT01", "Khai sinh", "viet", "ok", thoi_gian_ms=2200, tep=tmp_log)
        logs = kpi.doc_nhat_ky(tmp_log)
        self.assertEqual(len(logs), 2)

        ds_db = [
            {"ma_thu_tuc": "TT01", "trang_thai": "da_duyet"},
            {"ma_thu_tuc": "TT02", "trang_thai": "da_duyet"},
            {"ma_thu_tuc": "TT03", "trang_thai": "cho_duyet"},
        ]
        phan_hoi = [
            {"loai": "danh_gia_hieu", "ngon_ngu": "mong", "ten_thu_tuc": "Khai sinh"},
            {"loai": "danh_gia_chua_hieu", "ngon_ngu": "mong", "ten_thu_tuc": "Khai sinh"},
            {"loai": "can_can_bo", "ngon_ngu": "mong", "ten_thu_tuc": "Khai sinh"},
        ]
        res = kpi.tinh_chi_so_kpi(ds_db, phan_hoi, logs)
        self.assertEqual(res["so_da_duyet"], 2)
        self.assertEqual(res["ty_le_duyet_k11"], 66.7)
        self.assertEqual(res["tong_luot_tra_cuu_m1"], 2)
        self.assertEqual(res["ty_le_hieu"], 50.0)
        self.assertEqual(res["tb_phan_hoi_s_m3"], 2.0)
        self.assertTrue(res["dat_muc_tieu_m3"])

        qt_src = (REPO_ROOT / "giao_dien" / "quan_tri.py").read_text(encoding="utf-8")
        self.assertIn("Bảng KPI tự động (KT12)", qt_src)

    # #8: Upload kiểm tra dung lượng & tên tệp
    def test_08_upload_kiem_tra_dung_luong_va_ten_tep(self):
        qt_src = (REPO_ROOT / "giao_dien" / "quan_tri.py").read_text(encoding="utf-8")
        self.assertIn("len(raw_bytes) > GIOI_HAN_TEP", qt_src)
        self.assertIn("Path(uploaded_file.name).name", qt_src)

    # #9: Đóng kết nối DB an toàn ngay cả khi SQL lỗi
    def test_09_dong_ket_noi_db_khi_loi(self):
        kb.reload_kb()
        fake_cur = mock.MagicMock()
        fake_cur.execute.side_effect = RuntimeError("SQL error")
        fake_conn = mock.MagicMock()
        fake_conn.cursor.return_value.__enter__.return_value = fake_cur

        with mock.patch.dict(os.environ, {"LGB_ALLOW_MANIFEST_FALLBACK": "0"}, clear=False):
            with mock.patch.object(kb, "get_db_connection", return_value=fake_conn):
                self.assertEqual(kb.load_kb(), [])
        fake_conn.close.assert_called_once()
        kb.reload_kb()

    # #11: migrate_data.py không nuốt lỗi & đường dẫn động
    def test_11_migrate_data_duong_dan_dong_va_log_loi(self):
        m_src = (REPO_ROOT / "migrate_data.py").read_text(encoding="utf-8")
        self.assertIn("_resolve_data_dir", m_src)
        self.assertNotIn("except Exception:\n                pass", m_src)

    # #12: Escape HTML câu hỏi làm rõ của AI
    def test_12_escape_html_cau_hoi_ai(self):
        cd_src = (REPO_ROOT / "giao_dien" / "cong_dan.py").read_text(encoding="utf-8")
        self.assertIn("_html.escape(str(cau_hoi))", cd_src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
