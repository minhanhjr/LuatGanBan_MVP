# -*- coding: utf-8 -*-
"""Bộ kiểm thử tự động Đợt 2: DB ON CONFLICT (key), CT-01/KB cache, audio Dao, đa ngôn ngữ, KT12, UI."""
from __future__ import annotations

import ast
import json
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


def _ensure_stubs():
    if "psycopg2" not in sys.modules:
        try:
            import psycopg2  # noqa: F401
        except ImportError:
            pg = types.ModuleType("psycopg2")
            pg.connect = mock.MagicMock()
            extras = types.ModuleType("psycopg2.extras")
            extras.RealDictCursor = object
            pg.extras = extras
            sys.modules["psycopg2"] = pg
            sys.modules["psycopg2.extras"] = extras

    if "streamlit" not in sys.modules:
        try:
            import streamlit  # noqa: F401
        except ImportError:
            st = types.ModuleType("streamlit")
            st.session_state = {}
            sys.modules["streamlit"] = st

    try:
        from google.genai import types as _gt  # noqa: F401
        if not hasattr(_gt, "Part"):
            _gt.Part = types.SimpleNamespace(from_bytes=lambda **kw: kw)
    except Exception:
        pass


_ensure_stubs()

from core import database, kb, llm, ngon_ngu, router, simplify, stt, translate, tts  # noqa: E402
from tools import tao_audio_mms  # noqa: E402


class TestDot2NangCap(unittest.TestCase):
    def setUp(self):
        kb.reload_kb()
        simplify.xoa_cache_duyet_db()

    def tearDown(self):
        kb.reload_kb()
        simplify.xoa_cache_duyet_db()

    def test_01_ast_toan_bo_du_an(self):
        py_files = list(REPO_ROOT.rglob("*.py"))
        self.assertGreater(len(py_files), 28)
        for p in py_files:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

    def test_02_database_on_conflict_key_va_nguoi_duyet(self):
        fake_cur = mock.MagicMock()
        fake_cur.fetchall.return_value = []
        fake_conn = mock.MagicMock()
        fake_conn.cursor.return_value.__enter__.return_value = fake_cur

        with mock.patch.object(database, "get_db_connection", return_value=fake_conn):
            database.can_bo_cap_nhat_thu_tuc("1.001193", "Khai sinh", "ND VI", "", "", "APAG_han")
            sql_cap_nhat = fake_cur.execute.call_args[0][0]
            self.assertIn("ON CONFLICT (key) DO UPDATE", sql_cap_nhat)
            self.assertNotIn("ON CONFLICT (ma_thu_tuc)", sql_cap_nhat)
            self.assertIn("updated_at", sql_cap_nhat)

            n = database.dong_bo_thu_tuc_tu_extract([
                {"key": "2.000547", "ma_thu_tuc": "2.000547", "ten": "Ghi sổ hộ tịch", "nhom": "KHAI_SINH", "noi_dung_tieng_viet": "abc"},
                {"key": "2.000547", "ma_thu_tuc": "2.000547", "ten": "Ghi sổ hộ tịch", "nhom": "KHAI_TU"},
            ])
            self.assertEqual(n, 1)
            sql_ext = fake_cur.execute.call_args[0][0]
            params_ext = fake_cur.execute.call_args[0][1]
            self.assertIn("ON CONFLICT (key) DO UPDATE", sql_ext)
            self.assertEqual(json.loads(params_ext[3]), ["KHAI_SINH", "KHAI_TU"])

            database.lay_danh_sach_thu_tuc_cho_nguoi_dan("")
            sql_dan = fake_cur.execute.call_args[0][0]
            self.assertIn("nguoi_duyet", sql_dan)
            self.assertIn("key", sql_dan)

            database.admin_duyet_hoac_tu_choi("1.001193", "da_duyet", "admin_Minh")
            sql_duyet = fake_cur.execute.call_args[0][0]
            self.assertIn("ngay_duyet = CURRENT_TIMESTAMP", sql_duyet)
            self.assertIn("updated_at = CURRENT_TIMESTAMP", sql_duyet)

    def test_03_kb_khong_cache_vinh_vien_khi_db_loi(self):
        fake_cur_ok = mock.MagicMock()
        fake_cur_ok.fetchall.return_value = [
            {"key": "1.001193", "ma_thu_tuc": "1.001193", "ten_thu_tuc": "Khai sinh",
             "nhom": '["KHAI_SINH"]', "trang_thai": "da_duyet", "an": False}
        ]
        fake_conn_ok = mock.MagicMock()
        fake_conn_ok.cursor.return_value.__enter__.return_value = fake_cur_ok

        with mock.patch.dict(os.environ, {"LGB_ALLOW_MANIFEST_FALLBACK": "0"}, clear=False):
            with mock.patch.object(kb, "get_db_connection", side_effect=[RuntimeError("DB down"), fake_conn_ok]) as m_db:
                # Lần 1 DB lỗi -> trả rỗng nhưng KHÔNG cache cứng
                self.assertEqual(kb.load_kb(), [])
                # Lần 2 DB phục hồi -> tải được ngay
                ds = kb.load_kb()
                self.assertEqual(len(ds), 1)
                self.assertEqual(ds[0].key, "1.001193")
                # Lần 3 dùng cache trong RAM (không gọi thêm DB)
                ds2 = kb.load_kb()
                self.assertEqual(len(ds2), 1)
                self.assertEqual(m_db.call_count, 2)

    def test_04_simplify_ct01_thu_hoi_duyet_tuc_thi(self):
        # 1) DB có bài đã duyệt -> gắn tên người duyệt thực tế
        with mock.patch.object(
            database, "lay_danh_sach_thu_tuc_cho_nguoi_dan",
            return_value=[{"key": "1.001193", "ma_thu_tuc": "1.001193", "nguoi_duyet": "admin_Minh"}]
        ):
            d = simplify._gan_trang_thai_duyet({"_key": "1.001193"}, "1.001193", "1.001193")
            self.assertTrue(d["_da_duyet"])
            self.assertEqual(d["_nguoi_duyet"], "admin_Minh")

        # 2) Admin gỡ duyệt -> xóa cache duyệt và kiểm tra bản cache cũ bị thu hồi cờ _da_duyet
        simplify.xoa_cache_duyet_db()
        with mock.patch.object(database, "lay_danh_sach_thu_tuc_cho_nguoi_dan", return_value=[]):
            stale = {"_key": "1.001193", "_da_duyet": True, "_nguoi_duyet": "admin_Minh"}
            d2 = simplify._gan_trang_thai_duyet(stale, "1.001193", "1.001193")
            self.assertFalse(d2["_da_duyet"])
            self.assertNotIn("_nguoi_duyet", d2)

        # 3) Mất kết nối DB -> giữ trạng thái offline có sẵn
        simplify.xoa_cache_duyet_db()
        with mock.patch.object(database, "lay_danh_sach_thu_tuc_cho_nguoi_dan", side_effect=RuntimeError("offline")):
            cached = {"_key": "1.001193", "_da_duyet": True, "_nguoi_duyet": "admin_Minh"}
            d3 = simplify._gan_trang_thai_duyet(cached, "1.001193", "1.001193")
            self.assertTrue(d3["_da_duyet"])

        # 4) don_gian_hoa(dung_cache=False) không dùng cache đĩa của LLM
        with tempfile.TemporaryDirectory() as tmp:
            tt = kb.ThuTuc(key="1.001193", ma_thu_tuc="1.001193", ten="Khai sinh")
            with mock.patch.object(simplify, "CACHE_SIMPLIFIED", Path(tmp)), \
                 mock.patch.object(simplify, "goi_gemini_json", return_value={"kich_ban_doc": "ok"}) as m_llm, \
                 mock.patch.object(database, "lay_danh_sach_thu_tuc_cho_nguoi_dan", return_value=[]):
                simplify.don_gian_hoa(tt, dung_cache=False)
                self.assertIsNone(m_llm.call_args.kwargs.get("cache_dir"))

    def test_05_dao_audio_11_thu_tuc_va_9_he_thong(self):
        idx_path = REPO_ROOT / "data" / "audio_bank" / "index.json"
        idx = json.loads(idx_path.read_text(encoding="utf-8"))

        dao_tt = idx.get("theo_thu_tuc_dao") or {}
        self.assertEqual(len(dao_tt), 11)
        for ma, rel in dao_tt.items():
            p = REPO_ROOT / "data" / "audio_bank" / rel
            self.assertTrue(p.is_file(), f"Thiếu file audio Dao thủ tục: {p}")
            self.assertGreater(p.stat().st_size, 10_000)
            found, tang = tts.phat_ngon_ngu("", ma_ngon_ngu="dao", key=ma)
            self.assertEqual(found, p)
            self.assertEqual(tang, "audio_bank")

        dao_sys = idx.get("he_thong_dao") or {}
        self.assertEqual(len(dao_sys), 9)
        for k in ("sys_intro", "sys_clarify", "sys_out_of_scope", "sys_unclear_stt",
                  "sys_pending", "sys_disclaimer", "sys_network_err", "sys_unclear_law", "sys_replay"):
            self.assertIn(k, dao_sys)
            p = REPO_ROOT / "data" / "audio_bank" / dao_sys[k]
            self.assertTrue(p.is_file(), f"Thiếu file audio Dao hệ thống: {p}")
            self.assertGreater(p.stat().st_size, 10_000)

        self.assertEqual(len(idx.get("he_thong_mong") or {}), 8)

        mong_tt = idx.get("theo_thu_tuc") or {}
        self.assertEqual(len(mong_tt), 27)
        for ma, rel in mong_tt.items():
            p = REPO_ROOT / "data" / "audio_bank" / rel
            self.assertTrue(p.is_file(), f"Thiếu file audio Mông thủ tục: {p}")
            self.assertGreater(p.stat().st_size, 10_000)
            self.assertEqual(p.read_bytes()[4:8], b"ftyp", f"Header M4A không hợp lệ: {p}")
            found, tang = tts.phat_ngon_ngu("nyob zoo", ma_ngon_ngu="mong", key=ma)
            self.assertEqual(found, p)
            self.assertEqual(tang, "audio_bank")

    def test_06_da_ngon_ngu_va_r6_dich_nguoc_khong_cache(self):
        ma_bat = [n.ma for n in ngon_ngu.dang_dung()]
        for expected in ("mong", "dao", "tay", "hoa", "quang_dong", "khmer", "lao", "thai", "viet"):
            self.assertIn(expected, ma_bat)
        self.assertNotIn("bana", ma_bat)

        with mock.patch.object(translate, "goi_gemini", return_value="tôi muốn làm khai sinh") as m_t:
            for lang in ("hoa", "khmer", "dao", "thai"):
                translate.dich_sang_viet_tu("câu hỏi người dân", lang)
                self.assertIsNone(m_t.call_args.kwargs.get("cache_dir"), f"R6 vi phạm ở dịch ngược {lang}")

        self.assertEqual(stt._mime("sys_dao_01_v1.opus"), "audio/ogg")
        self.assertIn("dao", stt._PROMPT_THEO_TIENG)
        self.assertIn("khmer", stt._PROMPT_THEO_TIENG)

        # Fallback TTS: edge -> gtts & giọng Thái hoạt động (NiwatNeural)
        self.assertEqual(tts.CAU_HINH_TTS_CHUNG["thai"]["voice"], "th-TH-NiwatNeural")
        with mock.patch.object(tts, "tts_audio_bank", return_value=None), \
             mock.patch.object(tts, "_tts_edge_neural", return_value=None), \
             mock.patch.object(tts, "_tts_gtts", return_value=Path("fake.mp3")):
            p, tang = tts.phat_ngon_ngu("hello", ma_ngon_ngu="khmer", key="no_bank")
            self.assertEqual(p, Path("fake.mp3"))
            self.assertEqual(tang, "gtts_fallback")

        # Công cụ Meta MMS helper
        self.assertEqual(tao_audio_mms.ky_tu_khong_ho_tro("ab!c", {"a": 1, "b": 2, "c": 3}), ["!"])

    def test_07_kt12_tra_cuu_quan_tri_csv_st_iframe_dockerfile(self):
        cd = (REPO_ROOT / "giao_dien" / "cong_dan.py").read_text(encoding="utf-8")
        self.assertIn("_ghi_tra_cuu_khong_dinh_danh", cd)
        self.assertIn("ghi_phan_hoi_khong_dinh_danh", cd)
        self.assertIn('".opus"', cd)
        self.assertIn('b"OggS"', cd)
        self.assertIn('tts_audio_bank("", key=tt.key, ma_ngon_ngu="mong")', cd)
        self.assertIn('f"he_thong_{ma_nn}"', cd)
        self.assertIn("st.iframe", cd)

        gt = (REPO_ROOT / "giao_dien" / "gioi_thieu.py").read_text(encoding="utf-8")
        self.assertIn("Tiếng Dao", gt)
        self.assertIn("sys_dao_01_v1.opus", gt)

        md = (REPO_ROOT / "migrate_data.py").read_text(encoding="utf-8")
        self.assertIn("ON CONFLICT (key) DO UPDATE", md)

        qt = (REPO_ROOT / "giao_dien" / "quan_tri.py").read_text(encoding="utf-8")
        self.assertIn("csv.DictReader", qt)
        self.assertIn('if GLOSSARY_FILE.suffix.lower() == ".csv":', qt)
        self.assertGreaterEqual(qt.count("xoa_cache_duyet_db()"), 4)
        self.assertIn("NN.DANH_SACH", qt)

        dt = (REPO_ROOT / "giao_dien" / "doi_tac.py").read_text(encoding="utf-8")
        self.assertIn("def _tao_html_doi_tac", dt)
        self.assertIn("st.iframe", dt)

        app_py = (REPO_ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("st.iframe", app_py)

        df = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("python:3.11-slim-bookworm", df)
        self.assertIn("/app/file_dichvucong", df)
        self.assertIn("/app/data/cache/ben_vung", df)

        req = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertTrue(any(ln.strip().startswith("edge-tts") for ln in req.splitlines()))

    def test_08_tu_dong_chuyen_paid_va_free_key(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            orig_mode_file = llm.LLM_MODE_FILE
            orig_cache_models = llm.CACHE_MODELS
            orig_retry_sec = llm.THOI_HAN_KIEM_TRA_CREDIT
            orig_clients = dict(llm._clients)
            orig_da_chon = {k: dict(v) for k, v in llm._da_chon_tier.items()}
            orig_ds = dict(llm._danh_sach_tier)
            orig_sd = dict(llm._so_den_tier)
            try:
                llm.LLM_MODE_FILE = tmp / "llm_mode.json"
                llm.CACHE_MODELS = tmp / "models.json"
                llm.THOI_HAN_KIEM_TRA_CREDIT = 60.0
                llm._clients.clear()
                llm._da_chon_tier = {"paid": {}, "free": {}}
                llm._danh_sach_tier = {"paid": ["gemini-2.5-flash"], "free": ["gemini-2.5-flash"]}
                llm._so_den_tier = {"paid": {}, "free": {}}

                paid_has_credit = False
                calls = []

                def make_client(tier_name):
                    def gen_content(**kw):
                        calls.append(tier_name)
                        if tier_name == "paid" and not paid_has_credit:
                            raise RuntimeError(
                                "402 RESOURCE_EXHAUSTED. Your prepayment credits are depleted."
                            )
                        return types.SimpleNamespace(text=f"ok-{tier_name}")

                    cli = mock.MagicMock()
                    cli.models.generate_content.side_effect = gen_content
                    return cli

                clients_by_tier = {"paid": make_client("paid"), "free": make_client("free")}

                with mock.patch.dict(os.environ, {
                    "GEMINI_API_KEY": "paid-key-1",
                    "GEMINI_API_KEY_FREE": "free-key-2",
                }), mock.patch.object(llm, "get_client", side_effect=lambda api_key=None, tier=None: clients_by_tier[tier or "paid"]):
                    # 1. Hết credit Paid -> tự chuyển sang Free ngay trong cùng 1 lần gọi
                    out1 = llm.goi_gemini("Xin chao", cache_dir=None)
                    self.assertEqual(out1, "ok-free")
                    self.assertEqual(calls, ["paid", "free"])
                    st1 = llm.trang_thai_llm()
                    self.assertTrue(st1["paid_het_credit"])
                    self.assertEqual(st1["dang_dung"], "free")
                    self.assertEqual(st1["che_do"], "auto")

                    # 2. Trong thời gian cooldown -> đi thẳng vào Free, không chạm Paid
                    calls.clear()
                    out2 = llm.goi_gemini("Hoi tiep", cache_dir=None)
                    self.assertEqual(out2, "ok-free")
                    self.assertEqual(calls, ["free"])

                    # 3. STT dùng chung luồng auto Paid -> Free
                    stt_out = stt.stt_gemini(b"fakewav", ten_file="a.wav")
                    self.assertEqual(stt_out, "ok-free")

                    # 4. Hết cooldown & người dùng đã nạp thêm credit -> tự thử lại Paid và chuyển lại chế độ auto ưu tiên Paid
                    paid_has_credit = True
                    state = llm._doc_trang_thai_file()
                    state["paid_het_credit_luc"] = llm.time.time() - 120.0
                    llm._luu_trang_thai_file(state)

                    calls.clear()
                    out3 = llm.goi_gemini("Sau khi nap credit", cache_dir=None)
                    self.assertEqual(out3, "ok-paid")
                    self.assertEqual(calls, ["paid"])
                    st3 = llm.trang_thai_llm()
                    self.assertFalse(st3["paid_het_credit"])
                    self.assertEqual(st3["dang_dung"], "paid")
                    self.assertEqual(st3["che_do"], "auto")

                    # 5. Đổi chế độ thủ công & kiểm tra probe hồi phục ngay + offline router fallback
                    self.assertEqual(llm.dat_che_do_llm("free"), "free")
                    ok_probe, _ = llm.thu_khoi_phuc_paid_ngay()
                    self.assertTrue(ok_probe)
                    self.assertEqual(llm.trang_thai_llm()["che_do"], "auto")
                    self.assertEqual(llm.trang_thai_llm()["dang_dung"], "paid")

                    # Nếu probe gặp lại 402 -> tự đánh dấu hết credit và tiếp tục bản Free
                    paid_has_credit = False
                    ok_probe2, _ = llm.thu_khoi_phuc_paid_ngay()
                    self.assertFalse(ok_probe2)
                    self.assertEqual(llm.goi_gemini("Van chay ban free", cache_dir=None), "ok-free")

                fake_kb = {
                    "1.001193": kb.ThuTuc(key="1.001193", ma_thu_tuc="1.001193", ten="Thủ tục đăng ký khai sinh", nhom=["KHAI_SINH"], trang_thai="da_duyet"),
                    "1.000656": kb.ThuTuc(key="1.000656", ma_thu_tuc="1.000656", ten="Thủ tục đăng ký khai tử", nhom=["KHAI_TU"], trang_thai="da_duyet"),
                }
                with mock.patch.object(router, "phan_loai_nhom", side_effect=llm.LoiQuota("402")), \
                     mock.patch.object(router, "_tat_ca_thu_tuc", return_value=[]), \
                     mock.patch.object(router, "theo_key", side_effect=lambda k: fake_kb.get(k)):
                    r_ks = router.dinh_tuyen("vợ tôi mới đẻ em bé ở nhà, muốn đi làm giấy khai sinh cho con")
                    self.assertIsNotNone(r_ks.get("thu_tuc"))
                    self.assertEqual(r_ks["thu_tuc"].key, "1.001193")
                    r_kt = router.dinh_tuyen("làm giấy chứng tử cho người mất")
                    self.assertIsNotNone(r_kt.get("thu_tuc"))
                    self.assertEqual(r_kt["thu_tuc"].key, "1.000656")
            finally:
                llm.LLM_MODE_FILE = orig_mode_file
                llm.CACHE_MODELS = orig_cache_models
                llm.THOI_HAN_KIEM_TRA_CREDIT = orig_retry_sec
                llm._clients.clear()
                llm._clients.update(orig_clients)
                llm._da_chon_tier = orig_da_chon
                llm._danh_sach_tier = orig_ds
                llm._so_den_tier = orig_sd


if __name__ == "__main__":
    unittest.main(verbosity=2)
