# -*- coding: utf-8 -*-
"""NHIỆM VỤ 1a — Dịch Việt <-> ngôn ngữ dân tộc / cộng đồng, cắm-thay được.

Kết quả kiểm tra khả năng hỗ trợ tiếng Mông (tháng 9/2026):

  | Dịch vụ                  | Có tiếng Mông? | Mã ngôn ngữ | Ghi chú              |
  |--------------------------|----------------|-------------|----------------------|
  | Google Cloud Translation  | CÓ (bản NMT)  | hmn         | Không có ở tầng LLM  |
  | Azure AI Translator       | CÓ            | mww         | "Hmong Daw (Latin)"  |
  | AWS Translate             | KHÔNG         | —           |                      |
  | Gemini                    | CÓ (gián tiếp)| —           | Chất lượng thay đổi  |

  Tất cả đều trả về tiếng Mông Trắng (Hmong Daw) viết bằng RPA —
  KHÔNG phải chữ Mông của người Mông ở Việt Nam. Xem core/hmong/rpa_vi.py.
"""
from __future__ import annotations

import csv
import os
import re
from functools import lru_cache

from core.config import CACHE_SIMPLIFIED, DATA, HMONG_ORTHOGRAPHY, TRANSLATE_PROVIDER
from core.hmong.rpa_vi import rpa_sang_vi
from core.llm import goi_gemini

GLOSSARY_FILE = DATA / "glossary_hmong.csv"

SYSTEM_DICH = """\
Bạn là phiên dịch viên Việt – Mông cho Trung tâm trợ giúp pháp lý cấp xã.

QUY TẮC
1. Dịch sang tiếng Mông Trắng (Hmong Daw), viết bằng RPA (Romanized Popular
   Alphabet) — thanh điệu ghi bằng chữ cái cuối âm tiết.
2. Dịch để NGHE, không để đọc: câu ngắn, từ thông dụng trong đời sống bản làng.
3. Tên giấy tờ và tên cơ quan: dịch nghĩa rồi mở ngoặc giữ nguyên tiếng Việt.
   Ví dụ: "thẻ căn cước" -> "daim ntawv pov thawj tus kheej (the can cuoc)".
4. Con số, ngày, số tiền: GIỮ NGUYÊN dạng chữ số.
5. Không thêm, không bớt, không giải thích. Chỉ trả về bản dịch.
6. Từ nào không chắc, giữ nguyên tiếng Việt thay vì bịa từ Mông.
{glossary}
"""

SYSTEM_DICH_NGUOC = """\
Bạn là phiên dịch viên Mông – Việt. Người nói là bà con dân tộc Mông đang hỏi
về thủ tục hành chính. Dịch sang tiếng Việt tự nhiên, giữ đúng ý hỏi.
Chỉ trả về bản dịch, không giải thích.
"""


@lru_cache(maxsize=1)
def _glossary_block() -> str:
    """Thuật ngữ đã được người Mông bản địa chốt -> ép Gemini dùng đúng."""
    if not GLOSSARY_FILE.exists():
        return ""
    rows = []
    with GLOSSARY_FILE.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            vi, hm = (r.get("tieng_viet") or "").strip(), (r.get("tieng_mong_rpa") or "").strip()
            if vi and hm:
                rows.append(f'   - "{vi}" = "{hm}"')
    if not rows:
        return ""
    return "\n7. BẮT BUỘC dùng đúng các thuật ngữ đã chuẩn hoá sau:\n" + "\n".join(rows)


# --------------------------------------------------------------- providers
def _dich_gemini(text: str, sang_mong: bool) -> str:
    system = (SYSTEM_DICH.format(glossary=_glossary_block()) if sang_mong else SYSTEM_DICH_NGUOC)
    # Tuân thủ R6: chỉ cache bản dịch nội dung thủ tục chính thức (Việt -> Mông),
    # tuyệt đối không ghi ra đĩa câu nói gốc của người dân (Mông -> Việt).
    cache_dir = CACHE_SIMPLIFIED if sang_mong else None
    return goi_gemini(text, system=system, vai_tro="fast", temperature=0.1,
                      cache_dir=cache_dir, cache_tag="dich")


def _dich_google_nmt(text: str, sang_mong: bool) -> str:
    """Google Cloud Translation v2 — mã tiếng Mông là 'hmn'."""
    from google.cloud import translate_v2 as translate
    client = translate.Client()
    src, dst = ("vi", "hmn") if sang_mong else ("hmn", "vi")
    return client.translate(text, source_language=src, target_language=dst,
                            format_="text")["translatedText"]


def _dich_azure(text: str, sang_mong: bool) -> str:
    """Azure AI Translator — mã tiếng Mông là 'mww' (Hmong Daw)."""
    import requests
    key = os.environ["AZURE_TRANSLATOR_KEY"]
    region = os.environ.get("AZURE_TRANSLATOR_REGION", "southeastasia")
    src, dst = ("vi", "mww") if sang_mong else ("mww", "vi")
    r = requests.post(
        "https://api.cognitive.microsofttranslator.com/translate",
        params={"api-version": "3.0", "from": src, "to": dst},
        headers={"Ocp-Apim-Subscription-Key": key,
                 "Ocp-Apim-Subscription-Region": region,
                 "Content-Type": "application/json"},
        json=[{"Text": text}], timeout=20,
    )
    r.raise_for_status()
    return r.json()[0]["translations"][0]["text"]


_PROVIDERS = {
    "gemini": _dich_gemini,
    "google_nmt": _dich_google_nmt,
    "azure": _dich_azure,
}


def dich(text: str, *, sang_mong: bool = True, provider: str | None = None) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    provider = provider or TRANSLATE_PROVIDER
    if provider == "off":
        return text
    fn = _PROVIDERS.get(provider, _dich_gemini)
    try:
        return fn(text, sang_mong).strip()
    except Exception:
        if provider != "gemini":                 # tụt xuống Gemini nếu nhà cung cấp chính lỗi
            try:
                return _dich_gemini(text, sang_mong).strip()
            except Exception:
                pass
        return text                              # thà trả tiếng Việt hơn là trả rỗng


def dich_sang_mong(text: str, *, provider: str | None = None) -> dict:
    """Trả về cả 3 dạng để UI và TTS dùng chung một lần gọi API.

    {'rpa': 'Nyob zoo...', 'vn': 'Nhó rong...', 'hien_thi': ...}
    """
    rpa = dich(text, sang_mong=True, provider=provider)
    vn = rpa_sang_vi(rpa)
    return {
        "rpa": rpa,
        "vn": vn,
        "hien_thi": vn if HMONG_ORTHOGRAPHY == "vn" else rpa,
    }


def dich_sang_viet(text: str, *, provider: str | None = None) -> str:
    return dich(text, sang_mong=False, provider=provider)


# ============================================================== TIẾNG TÀY
# Không dịch vụ dịch thương mại nào hỗ trợ tiếng Tày (Google Translate, Azure,
# AWS — kiểm tra tháng 9/2026), nên chỉ có một đường: Gemini.
# Đây là BẢN DEMO: chưa có người Tày bản địa duyệt thuật ngữ.
GLOSSARY_TAY_FILE = DATA / "glossary_tay.csv"     # cột: tieng_viet, tieng_tay

SYSTEM_DICH_TAY = """\
Bạn là phiên dịch viên người Tày, làm việc cho Trung tâm trợ giúp pháp lý cấp
xã ở vùng Đông Bắc (Cao Bằng, Lạng Sơn, Bắc Kạn, Thái Nguyên, Quảng Ninh).
Nhiệm vụ: DỊCH THẬT đoạn tiếng Việt sang TIẾNG TÀY để đọc cho bà con nghe.

QUY TẮC
1. Viết bằng chữ Tày–Nùng hệ Latinh (dấu thanh viết như chữ quốc ngữ).
2. Phải là câu tiếng Tày thật: dùng từ Tày, ngữ pháp Tày. KHÔNG được trả lại
   nguyên câu tiếng Việt hay chỉ đổi vài chữ.
3. Chỉ giữ nguyên tiếng Việt cho: tên giấy tờ (giấy khai sinh, căn cước...),
   tên cơ quan (Ủy ban nhân dân xã...), tên thủ tục. Mọi phần còn lại dịch sang Tày.
4. Con số, ngày, số tiền: giữ nguyên dạng chữ số.
5. Câu ngắn, lời lẽ gần gũi như người trong bản nói với nhau, ngắt dấu phẩy và dấu chấm đúng nhịp nghỉ hơi.
6. Không thêm, không bớt ý, không giải thích, không ghi chú. Chỉ trả về bản dịch.
{glossary}
"""

# Tỷ lệ âm tiết trùng với câu tiếng Việt gốc. Tiếng Tày có nhiều từ mượn Hán-Việt
# nên trùng một phần là bình thường; trùng quá mức này gần như chắc chắn là
# model đã không dịch mà trả lại tiếng Việt.
NGUONG_TRUNG_TIENG_VIET = 0.8


def _ty_le_trung(nguon: str, dich_text: str) -> float:
    tach = lambda t: re.findall(r"\w+", t.lower())
    a, b = set(tach(nguon)), tach(dich_text)
    return (sum(1 for w in b if w in a) / len(b)) if b else 1.0


SYSTEM_DICH_TAY_NGUOC = """\
Bạn là phiên dịch viên Tày – Việt. Người nói là bà con dân tộc Tày (có thể
lẫn tiếng Nùng hoặc tiếng Việt) đang hỏi về thủ tục hành chính. Dịch sang
tiếng Việt tự nhiên, giữ đúng ý hỏi. Chỉ trả về bản dịch, không giải thích.
"""


@lru_cache(maxsize=1)
def _glossary_tay() -> str:
    if not GLOSSARY_TAY_FILE.exists():
        return ""
    rows = []
    with GLOSSARY_TAY_FILE.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            vi, tay = (r.get("tieng_viet") or "").strip(), (r.get("tieng_tay") or "").strip()
            if vi and tay:
                rows.append(f'   - "{vi}" = "{tay}"')
    if not rows:
        return ""
    return "\n7. BẮT BUỘC dùng đúng các thuật ngữ đã chuẩn hoá sau:\n" + "\n".join(rows)


def dich_sang_tay(text: str) -> str:
    """Việt -> Tày bằng model Gemini mạnh nhất tài khoản gọi được.

    Nếu bản dịch gần như trùng tiếng Việt (model không biết dịch) thì yêu cầu
    dịch lại một lần; vẫn trùng thì ném lỗi để giao diện báo 'chưa sẵn sàng'
    — không đọc tiếng Việt rồi gọi đó là tiếng Tày.
    """
    text = (text or "").strip()
    if not text:
        return ""
    system = SYSTEM_DICH_TAY.format(glossary=_glossary_tay())
    kq = goi_gemini(text, system=system, vai_tro="quality",
                    temperature=0.2, cache_tag="dich_tay_v2").strip()
    if kq and _ty_le_trung(text, kq) < NGUONG_TRUNG_TIENG_VIET:
        return kq

    nhac_lai = ("Bản dịch trước gần như vẫn là tiếng Việt. Hãy dịch THẬT sang "
                "tiếng Tày, dùng từ ngữ Tày, chỉ giữ tiếng Việt cho tên giấy tờ "
                "và tên cơ quan.\n\nĐoạn cần dịch:\n" + text)
    kq = goi_gemini(nhac_lai, system=system, vai_tro="quality",
                    temperature=0.4, cache_tag="dich_tay_v2_lai").strip()
    if kq and _ty_le_trung(text, kq) < NGUONG_TRUNG_TIENG_VIET:
        return kq
    raise RuntimeError("Gemini chưa dịch được sang tiếng Tày (kết quả vẫn là tiếng Việt)")


def dich_tay_sang_viet(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    try:
        # Tuân thủ R6: không ghi câu nói gốc của người dân ra ổ đĩa
        return goi_gemini(text, system=SYSTEM_DICH_TAY_NGUOC, vai_tro="quality",
                          temperature=0.1, cache_dir=None, cache_tag="dich_tay_nguoc_v2").strip()
    except Exception:
        return text


# ============================================================== ĐA NGÔN NGỮ (VĂN NÓI TỰ NHIÊN)
CAU_HINH_DICH_CHUNG: dict[str, dict[str, str]] = {
    "hoa": {
        "ten": "tiếng Hoa Phổ thông",
        "quy_tac": "Viết bằng chữ Hán giản thể, câu khẩu ngữ tự nhiên như người dân nói chuyện.",
        "chu_thich": "chữ Hán giản thể · bản dịch máy (đọc giọng neural tự nhiên)",
        "vai_tro": "fast",
    },
    "quang_dong": {
        "ten": "tiếng Hoa Quảng Đông",
        "quy_tac": "Viết bằng khẩu ngữ Quảng Đông (chữ Hán phồn thể dùng từ tự nhiên của người Quảng Đông/Chợ Lớn, không dịch cứng kiểu văn viết).",
        "chu_thich": "khẩu ngữ Quảng Đông · bản dịch máy (đọc giọng neural tự nhiên)",
        "vai_tro": "fast",
    },
    "khmer": {
        "ten": "tiếng Khmer",
        "quy_tac": "Viết bằng chữ Khmer chuẩn (Khmer script), văn nói lịch sự, gần gũi với bà con Khmer Nam Bộ.",
        "chu_thich": "chữ Khmer · bản dịch máy (đọc giọng neural tự nhiên)",
        "vai_tro": "quality",
    },
    "lao": {
        "ten": "tiếng Lào",
        "quy_tac": "Viết bằng chữ Lào chuẩn (Lao script), văn nói nhẹ nhàng, dễ hiểu.",
        "chu_thich": "chữ Lào · bản dịch máy (đọc giọng neural tự nhiên)",
        "vai_tro": "fast",
    },
    "thai": {
        "ten": "tiếng Thái",
        "quy_tac": "Viết bằng chữ Thái chuẩn (Thai script), câu ngắn, thân thiện, dễ nghe.",
        "chu_thich": "chữ Thái · bản dịch thử nghiệm (giọng neural tiếng Thái chuẩn)",
        "vai_tro": "fast",
    },
    "bana": {
        "ten": "tiếng Ba Na",
        "quy_tac": "Viết bằng chữ Ba Na hệ Latinh chuẩn Việt Nam (Bahnar), câu ngắn, dùng từ đời thường.",
        "chu_thich": "chữ Ba Na · bản dịch thử nghiệm, chưa được duyệt",
        "vai_tro": "quality",
    },
}


def _tao_system_dich_noi(ten_tieng: str, quy_tac_chu: str) -> str:
    return (
        f"Bạn là cán bộ tiếp dân nói {ten_tieng} tại bộ phận một cửa xã.\n"
        f"Nhiệm vụ: dịch đoạn hướng dẫn tiếng Việt sang {ten_tieng} ĐỂ ĐỌC THÀNH TIẾNG cho bà con nghe.\n\n"
        "QUY TẮC ĐỂ GIỌNG ĐỌC TRẦM BỔNG, TỰ NHIÊN NHƯ NGƯỜI NÓI:\n"
        f"1. {quy_tac_chu}\n"
        "2. Dùng văn nói đời thường, ấm áp, gần gũi; tuyệt đối tránh giọng văn công văn khô cứng.\n"
        "3. Chia câu ngắn gọn (khoảng 8–14 từ), đặt dấu phẩy và dấu chấm đúng nhịp ngắt hơi để "
        "hệ thống đọc lên xuống giọng tự nhiên, không bị đọc đều đều như máy.\n"
        "4. Giữ chính xác mọi con số, số ngày, lệ phí, tên giấy tờ quan trọng.\n"
        "5. Chỉ trả về phần nội dung đã dịch, không giải thích, không tiêu đề thừa."
    )


def dich_ngon_ngu(text: str, ma_ngon_ngu: str) -> str:
    """Dịch văn bản tiếng Việt sang một ngôn ngữ đã cấu hình trong CAU_HINH_DICH_CHUNG."""
    text = (text or "").strip()
    if not text or ma_ngon_ngu == "viet":
        return text
    if ma_ngon_ngu == "tay":
        return dich_sang_tay(text)
    if ma_ngon_ngu == "mong":
        return dich_sang_mong(text)["hien_thi"]
    cfg = CAU_HINH_DICH_CHUNG.get(ma_ngon_ngu)
    if not cfg:
        return ""
    system = _tao_system_dich_noi(cfg["ten"], cfg["quy_tac"])
    return goi_gemini(
        text,
        system=system,
        vai_tro=cfg.get("vai_tro", "fast"),
        temperature=0.2,
        cache_tag=f"dich_{ma_ngon_ngu}_noi_v1",
    ).strip()


def dich_sang_viet_tu(text: str, ma_ngon_ngu: str) -> str:
    """Dịch câu hỏi của bà con từ ngôn ngữ bất kỳ về tiếng Việt để phân loại thủ tục."""
    text = (text or "").strip()
    if not text or ma_ngon_ngu == "viet":
        return text
    if ma_ngon_ngu == "mong":
        return dich_sang_viet(text)
    if ma_ngon_ngu == "tay":
        return dich_tay_sang_viet(text)
    cfg = CAU_HINH_DICH_CHUNG.get(ma_ngon_ngu)
    ten = cfg["ten"] if cfg else ma_ngon_ngu
    system = (
        f"Bạn là phiên dịch viên {ten} – tiếng Việt. Người nói đang hỏi về thủ tục hành chính. "
        "Hãy dịch sang tiếng Việt tự nhiên, giữ đúng ý hỏi. Chỉ trả về bản dịch, không giải thích."
    )
    try:
        # Tuân thủ R6: không ghi câu nói gốc của người dân ra ổ đĩa
        return goi_gemini(
            text,
            system=system,
            vai_tro="fast",
            temperature=0.1,
            cache_dir=None,
            cache_tag=f"dich_{ma_ngon_ngu}_vi_v1",
        ).strip()
    except Exception:
        return text
