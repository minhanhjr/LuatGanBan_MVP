# -*- coding: utf-8 -*-
"""Sinh sẵn kho âm thanh từ Meta MMS ("muse": facebook/mms-tts-*) ngoài VPS.

Chạy công cụ này trên máy cá nhân hoặc Google Colab (không cần cài PyTorch lên VPS):
  pip install transformers torch scipy google-genai

Ví dụ:
  python tools/tao_audio_mms.py --ngon-ngu bana --chi-lay 3
  python tools/tao_audio_mms.py --ngon-ngu khmer --speaking-rate 0.95

Tự động:
  1. Đọc kịch bản đã tóm tắt từ data/cache/simplified/tt_<key>_*.json (hoặc manifest).
  2. Dịch bằng giọng văn nói tự nhiên (core.translate) sang ngôn ngữ đích.
  3. Kiểm tra ký tự không có trong từ điển tokenizer MMS (cảnh báo tránh đọc câm).
  4. Tổng hợp giọng bằng Meta MMS VITS (`speaking_rate=0.95`, `noise_scale=0.667`)
     ra `data/audio_bank/thu_tuc/<ma>/<ma_thu_tuc>.wav` và cập nhật `index.json`.
"""
from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MMS_MODELS: dict[str, dict[str, str]] = {
    "khmer": {"model": "facebook/mms-tts-khm", "ten": "Tiếng Khmer"},
    "bana": {"model": "facebook/mms-tts-bdq", "ten": "Tiếng Ba Na"},
    "thai_den": {"model": "facebook/mms-tts-blt", "ten": "Tiếng Thái Đen"},
    "hoa_he": {"model": "facebook/mms-tts-hak", "ten": "Tiếng Hoa Hẹ"},
    "hoa_man_nam": {"model": "facebook/mms-tts-nan", "ten": "Tiếng Hoa Mân Nam"},
    "la_hu": {"model": "facebook/mms-tts-lhu", "ten": "Tiếng La Hủ"},
    "mnong": {"model": "facebook/mms-tts-cmo-script_khmer", "ten": "Tiếng M'nông Trung"},
    "lao": {"model": "facebook/mms-tts-lao", "ten": "Tiếng Lào"},
}


def ky_tu_khong_ho_tro(text: str, vocab: dict[str, int]) -> list[str]:
    """Liệt kê ký tự không có trong vocab tokenizer MMS (trừ khoảng trắng/xuống dòng)."""
    thieu: list[str] = []
    for ch in text:
        if ch.isspace() or ch in vocab or ch.lower() in vocab:
            continue
        if ch not in thieu:
            thieu.append(ch)
    return thieu


def luu_wav_16bit(path: Path, waveform, sample_rate: int) -> None:
    import numpy as np

    pcm = np.clip(waveform.squeeze().cpu().numpy(), -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())


def doc_kich_ban_da_tom_tat(key: str) -> str:
    from core.config import CACHE_SIMPLIFIED
    from core.simplify import CAU_HOI_MAC_DINH, _cache_file, thanh_van_ban_doc

    cf = _cache_file(key, CAU_HOI_MAC_DINH)
    if not cf.exists():
        matches = sorted(CACHE_SIMPLIFIED.glob(f"tt_{key}_*.json"))
        cf = matches[0] if matches else cf
    if not cf.exists():
        return ""
    data = json.loads(cf.read_text(encoding="utf-8"))
    return thanh_van_ban_doc(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sinh sẵn kho giọng Meta MMS (offline ngoài VPS).")
    parser.add_argument("--ngon-ngu", required=True, choices=sorted(MMS_MODELS), help="Mã ngôn ngữ mục tiêu")
    parser.add_argument("--speaking-rate", type=float, default=0.95, help="Tốc độ nói (<1.0 chậm rõ hơn)")
    parser.add_argument("--noise-scale", type=float, default=0.667, help="Độ biến thiên ngữ điệu VITS")
    parser.add_argument("--chi-lay", type=int, default=0, help="Giới hạn N thủ tục đầu để test nhanh")
    parser.add_argument("--ghi-de", action="store_true", help="Tạo lại kể cả khi file đã tồn tại")
    args = parser.parse_args()

    from core.config import AUDIO_BANK, MANIFEST
    from core.translate import dich_ngon_ngu

    try:
        import torch
        from transformers import AutoTokenizer, VitsModel, set_seed
    except ImportError:
        print("Cần cài trên máy tạo audio: pip install transformers torch numpy", file=sys.stderr)
        return 1

    if not MANIFEST.exists():
        print(f"Không tìm thấy {MANIFEST}", file=sys.stderr)
        return 1

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    ds = manifest.get("thu_tuc", [])
    if args.chi_lay > 0:
        ds = ds[:args.chi_lay]

    model_id = MMS_MODELS[args.ngon_ngu]["model"]
    print(f"Đang tải model Meta MMS: {model_id} ...")
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = VitsModel.from_pretrained(model_id)
    model.speaking_rate = args.speaking_rate
    model.noise_scale = args.noise_scale
    vocab = tokenizer.get_vocab()

    idx_path = AUDIO_BANK / "index.json"
    idx_data = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {}
    sec_key = f"theo_thu_tuc_{args.ngon_ngu}"
    sec_map = dict(idx_data.get(sec_key) or {})

    da_tao = 0
    for tt in ds:
        key = str(tt.get("key") or tt.get("ma_thu_tuc") or "").strip()
        if not key:
            continue
        out_wav = AUDIO_BANK / "thu_tuc" / args.ngon_ngu / f"{key}.wav"
        if out_wav.exists() and not args.ghi_de:
            sec_map[key] = out_wav.relative_to(AUDIO_BANK).as_posix()
            continue

        kich_ban_vi = doc_kich_ban_da_tom_tat(key)
        if not kich_ban_vi:
            print(f"  [bỏ qua] {key}: chưa có bản tóm tắt trong cache")
            continue

        ban_dich = dich_ngon_ngu(kich_ban_vi, args.ngon_ngu)
        if not ban_dich:
            print(f"  [bỏ qua] {key}: chưa cấu hình dịch cho {args.ngon_ngu}")
            continue

        thieu = ky_tu_khong_ho_tro(ban_dich, vocab)
        if thieu:
            print(f"  [cảnh báo vocab] {key}: ký tự chưa có trong MMS vocab: {thieu}")

        inputs = tokenizer(ban_dich, return_tensors="pt")
        set_seed(42)
        with torch.no_grad():
            waveform = model(**inputs).waveform[0]
        luu_wav_16bit(out_wav, waveform, model.config.sampling_rate)
        sec_map[key] = out_wav.relative_to(AUDIO_BANK).as_posix()
        da_tao += 1
        print(f"  [OK] {key} -> {sec_map[key]}")

    idx_data[sec_key] = dict(sorted(sec_map.items()))
    idx_data.setdefault("nguon_audio", {})[args.ngon_ngu] = "mms"
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    idx_path.write_text(json.dumps(idx_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Hoàn tất: tạo mới {da_tao} file audio Meta MMS, đã cập nhật {idx_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
