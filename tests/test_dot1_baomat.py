# -*- coding: utf-8 -*-
"""Bộ kiểm thử tự động xác minh toàn bộ bản vá Đợt 1 (bảo mật, R6, lưu trữ bền vững, phân quyền)."""
from __future__ import annotations

import ast
import json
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

    if "google" not in sys.modules:
        try:
            from google import genai  # noqa: F401
        except ImportError:
            g = types.ModuleType("google")
            genai = types.ModuleType("google.genai")
            genai.Client = mock.MagicMock()
            gtypes = types.ModuleType("google.genai.types")
            gtypes.GenerateContentConfig = lambda **kw: kw
            genai.types = gtypes
            g.genai = genai
            sys.modules["google"] = g
            sys.modules["google.genai"] = genai
            sys.modules["google.genai.types"] = gtypes


_ensure_stubs()

from core import auth, config, kpi, llm, router, translate  # noqa: E402
from giao_dien import van_ban_ui  # noqa: E402


class TestDot1BaoMat(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_users = auth.USERS_FILE
        auth.USERS_FILE = Path(self._tmpdir.name) / "users.json"
        auth.xoa_khoa_dang_nhap(None)
        auth.khoi_tao_mac_dinh(ghi_de=True)

    def tearDown(self):
        auth.xoa_khoa_dang_nhap(None)
        auth.USERS_FILE = self._orig_users
        self._tmpdir.cleanup()

    def test_01_ast_tat_ca_file_py(self):
        py_files = list(REPO_ROOT.rglob("*.py"))
        self.assertGreater(len(py_files), 25)
        for p in py_files:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

    def test_02_gitignore_va_dockerignore_khong_lo_env_va_khong_inline_comment(self):
        gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        di = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        for line in gi:
            s = line.strip()
            if s and not s.startswith("#"):
                self.assertNotIn("#", s, f"Inline comment làm hỏng quy tắc .gitignore: {s}")
        for pat in (".env", "data/users.json", "data/cache/audio/", "data/cache/ben_vung/",
                    "data/cache/simplified/nhom_*.json"):
            self.assertIn(pat, gi)
            self.assertIn(pat, di)

        cfg = (REPO_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("showErrorDetails = false", cfg)

    def test_03_r6_router_va_dich_nguoc_khong_ghi_o_dia(self):
        with mock.patch.object(router, "goi_gemini_json", return_value={"nhom": "KHAI_SINH", "do_tin_cay": 0.9}) as m_r:
            router.phan_loai_nhom("vợ tôi mới sinh con")
            self.assertIsNone(m_r.call_args.kwargs.get("cache_dir"))

        with mock.patch.object(router, "danh_sach_rut_gon", return_value=[{"key": "a"}, {"key": "b"}]), \
             mock.patch.object(router, "goi_gemini_json", return_value={"key": "a", "do_tin_cay": 0.9}) as m_c:
            router.chon_thu_tuc("vợ tôi mới sinh con", "KHAI_SINH")
            self.assertIsNone(m_c.call_args.kwargs.get("cache_dir"))

        with mock.patch.object(translate, "goi_gemini", return_value="kết quả") as m_t:
            translate.dich_sang_viet("câu hỏi tiếng Mông")
            self.assertIsNone(m_t.call_args.kwargs.get("cache_dir"))

            translate.dich_tay_sang_viet("câu hỏi tiếng Tày")
            self.assertIsNone(m_t.call_args.kwargs.get("cache_dir"))

            translate._dich_gemini("nội dung thủ tục chính thức", sang_mong=True)
            self.assertEqual(m_t.call_args.kwargs.get("cache_dir"), config.CACHE_SIMPLIFIED)

    def test_04_llm_cache_hong_tu_phuc_hoi(self):
        tmp_cache = Path(self._tmpdir.name) / "cache"
        tmp_cache.mkdir(parents=True, exist_ok=True)
        ck = llm._key("test", "fast", None, "xin chao", "")
        cfile = tmp_cache / f"test_{ck}.json"
        cfile.write_text("{corrupt json", encoding="utf-8")

        fake_resp = types.SimpleNamespace(text="chao ban")
        fake_client = mock.MagicMock()
        fake_client.models.generate_content.return_value = fake_resp

        with mock.patch.object(llm, "get_client", return_value=fake_client), \
             mock.patch.object(llm, "chon_model", return_value="gemini-2.5-flash"):
            out = llm.goi_gemini("xin chao", cache_dir=tmp_cache, cache_tag="test")

        self.assertEqual(out, "chao ban")
        reloaded = json.loads(cfile.read_text(encoding="utf-8"))
        self.assertEqual(reloaded["text"], "chao ban")

    def test_05_auth_rate_limit_va_giu_nguyen_mat_khau(self):
        # Giữ nguyên tài khoản/mật khẩu hiện tại hoạt động bình thường
        u = auth.kiem_tra_dang_nhap("admin_Minh", "admin")
        self.assertIsNotNone(u)
        self.assertEqual(u["vai_tro"], "admin")

        # 5 lần sai liên tiếp kích hoạt tạm khóa
        for _ in range(auth.MAX_SAI_LIEN_TIEP):
            self.assertIsNone(auth.kiem_tra_dang_nhap("admin_Minh", "sai_mk"))
        self.assertGreater(auth.kiem_tra_khoa_dang_nhap("admin_Minh"), 0)

        # Đang khóa -> kể cả mật khẩu đúng vẫn bị chặn (không gọi PBKDF2)
        with mock.patch.object(auth, "bam", side_effect=AssertionError("Không được chạy PBKDF2 khi đang bị khóa")):
            self.assertIsNone(auth.kiem_tra_dang_nhap("admin_Minh", "admin"))

        # Xóa khóa -> đăng nhập lại bình thường
        auth.xoa_khoa_dang_nhap("admin_Minh")
        self.assertEqual(auth.kiem_tra_khoa_dang_nhap("admin_Minh"), 0)
        self.assertIsNotNone(auth.kiem_tra_dang_nhap("admin_Minh", "admin"))

    def test_06_luu_tru_ben_vung_va_di_chuyen_ban_cu(self):
        self.assertEqual(auth._DEFAULT_USERS_FILE.parent, config.BEN_VUNG)
        self.assertEqual(kpi.NHAT_KY_FILE.parent, config.BEN_VUNG)
        self.assertEqual(kpi.PHAN_HOI_FILE.parent, config.BEN_VUNG)
        # Vùng bền vững nằm trong data/cache nhưng tách khỏi simplified và audio
        self.assertEqual(config.BEN_VUNG.parent, config.DATA / "cache")
        self.assertNotEqual(config.BEN_VUNG, config.CACHE_SIMPLIFIED)
        self.assertNotEqual(config.BEN_VUNG, config.CACHE_AUDIO)

        src = Path(self._tmpdir.name) / "old.md"
        dst = Path(self._tmpdir.name) / "ben_vung" / "new.md"
        src.write_text("nội dung cũ", encoding="utf-8")
        config.di_chuyen_tu_ban_cu(dst, src)
        self.assertEqual(dst.read_text(encoding="utf-8"), "nội dung cũ")
        # Không ghi đè nếu tệp đích đã tồn tại
        dst.write_text("nội dung mới", encoding="utf-8")
        config.di_chuyen_tu_ban_cu(dst, src)
        self.assertEqual(dst.read_text(encoding="utf-8"), "nội dung mới")

        ph = Path(self._tmpdir.name) / "phan_hoi.jsonl"
        kpi.ghi_phan_hoi_khong_dinh_danh({"loai": "danh_gia_hieu", "ngon_ngu": "mong"}, tep=ph)
        self.assertEqual(len(kpi.doc_phan_hoi(ph)), 1)

    def test_07_loc_html_an_toan_chong_xss(self):
        mau_doc = (
            '<h2 style="text-align: center; color: #003366;">Điều khoản</h2>'
            '<script>alert(1)</script>'
            '<scr<script>ipt>alert(2)</script>'
            '<iframe src="https://evil.test"></iframe>'
            '<img src="x" onerror="alert(3)">'
            '<img src="data:image/png;base64,iVBORw0KGgo=" style="width:120pt">'
            '<a href="javascript:alert(4)">bấm</a>'
            '<a href="&#106;avascript:alert(5)">bấm2</a>'
            '<a href="https://luatganban.com" onclick="evil()">Hợp lệ</a>'
            '<div style="background:url(javascript:alert(6))">Nội dung</div>'
            '\n> Trích dẫn Markdown với x < 5'
        )
        sach = van_ban_ui.loc_html_an_toan(mau_doc)
        self.assertNotIn("<script", sach.lower())
        self.assertNotIn("<iframe", sach.lower())
        self.assertNotIn("onerror", sach.lower())
        self.assertNotIn("onclick", sach.lower())
        self.assertNotIn("javascript:", sach.lower())
        self.assertNotIn("url(", sach.lower())
        # Nội dung an toàn và định dạng Word/Markdown vẫn giữ nguyên
        self.assertIn("Điều khoản", sach)
        self.assertIn("text-align: center", sach)
        self.assertIn("data:image/png;base64,iVBORw0KGgo=", sach)
        self.assertIn('href="https://luatganban.com"', sach)
        self.assertIn("> Trích dẫn Markdown với x < 5", sach)

    def test_08_rbac_duyet_va_xac_nhan_khoi_phuc(self):
        qt = (REPO_ROOT / "giao_dien" / "quan_tri.py").read_text(encoding="utf-8")
        self.assertIn("la_admin_duyet = auth.la_admin()", qt)
        self.assertIn("if la_admin_duyet:", qt)
        self.assertIn("chk_xn_xoa_cache", qt)
        self.assertIn("p.name.startswith(\"tt_\")", qt)

        tk = (REPO_ROOT / "giao_dien" / "tai_khoan.py").read_text(encoding="utf-8")
        self.assertIn("KHOI_PHUC", tk)
        self.assertIn("doc_nhat_ky()", tk)

        gt = (REPO_ROOT / "giao_dien" / "gioi_thieu.py").read_text(encoding="utf-8")
        dk = (REPO_ROOT / "giao_dien" / "dieu_khoan.py").read_text(encoding="utf-8")
        self.assertIn("DATA_DIR = BEN_VUNG", gt)
        self.assertIn("DATA_DIR = BEN_VUNG", dk)


if __name__ == "__main__":
    unittest.main(verbosity=2)
