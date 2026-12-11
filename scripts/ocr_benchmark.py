#!/usr/bin/env python
"""Repeatable local OCR benchmark (PRD 10).

Generates controlled degraded variants of labelled synthetic receipts
(clean / blurred / faded / low-res / rotated / shadowed), runs the real
local pipeline (OpenCV preprocessing -> configured engine -> deterministic
extraction) and reports, per degradation: field-extraction accuracy,
character error rate of the extracted total/invoice fields vs ground
truth, and seconds per image.

Usage:
    python scripts/ocr_benchmark.py [--engine paddle|tesseract|auto] [--samples N]

No network calls are made by Sealit itself; note that PaddleOCR may
download its model files on first use in a fresh environment.

Ground truth here is synthetic and labelled by construction. For the
published SROIE/CORD corpora, point --dataset-dir at a folder of images
with same-stem .txt ground truth files; the same metrics are reported.
"""
import argparse
import difflib
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()  # noqa: E402


RECEIPT_LINES = [
    "TechWorld Retail Ltd",
    "Invoice No: INV-2026-0042",
    "Date: 11/12/2026",
    "USB-C Cable x2  499.00",
    "Wireless Mouse  899.00",
    "Subtotal: 1398.00",
    "VAT: 69.90",
    "Discount: -50.00",
    "Delivery: 40.00",
    "Grand Total: 1457.90 USD",
    "S/N: AB12CD3456",
]

GROUND_TRUTH = {
    "invoice_number": "INV-2026-0042",
    "total": "1457.90",
    "serial_number": "AB12CD3456",
    "purchase_date": "2026-12-11",
}


def render_receipt():
    import cv2
    import numpy as np

    image = np.full((700, 900, 3), 250, dtype=np.uint8)
    for i, line in enumerate(RECEIPT_LINES):
        scale = 1.1 if i == 0 else 0.85
        thickness = 3 if i == 0 else 2
        cv2.putText(image, line, (40, 80 + i * 58), cv2.FONT_HERSHEY_SIMPLEX, scale, (15, 15, 15), thickness)
    return image


def degrade(image, kind):
    import cv2
    import numpy as np

    rng = np.random.default_rng(42)
    if kind == "clean":
        return image.copy()
    if kind == "blurred":
        return cv2.GaussianBlur(image, (9, 9), 0)
    if kind == "faded":
        return cv2.addWeighted(image, 0.45, np.full_like(image, 255), 0.55, 0)
    if kind == "lowres":
        small = cv2.resize(image, (220, 170), interpolation=cv2.INTER_AREA)
        return cv2.resize(small, (900, 700), interpolation=cv2.INTER_NEAREST)
    if kind == "rotated":
        matrix = cv2.getRotationMatrix2D((450, 350), 6, 1.0)
        return cv2.warpAffine(image, matrix, (900, 700), borderValue=(255, 255, 255))
    if kind == "perspective":
        source = np.array([[0, 0], [899, 0], [899, 699], [0, 699]], dtype=np.float32)
        destination = np.array([[120, 40], [800, 110], [860, 650], [60, 600]], dtype=np.float32)
        matrix = cv2.getPerspectiveTransform(source, destination)
        return cv2.warpPerspective(image, matrix, (900, 700), borderValue=(255, 255, 255))
    if kind == "shadow":
        shadow = np.linspace(120, 255, 900, dtype=np.uint8)
        gradient = np.tile(shadow, (700, 1))
        gradient3 = cv2.cvtColor(gradient, cv2.COLOR_GRAY2BGR)
        return cv2.multiply(image, gradient3, scale=1 / 255.0)
    if kind == "noisy":
        noise = rng.normal(0, 18, image.shape)
        return np.clip(image.astype(float) + noise, 0, 255).astype(np.uint8)
    raise ValueError(kind)


def cer(reference, hypothesis):
    if not reference:
        return 0.0
    ratio = difflib.SequenceMatcher(None, reference, hypothesis or "").ratio()
    return max(0.0, 1.0 - ratio)


def _normalize(text):
    return " ".join((text or "").split())


def run_dataset(engine_name, dataset_dir, limit=0):
    """SROIE/CORD-style evaluation: images with same-stem .txt ground truth.

    Reports mean character-error-rate of full OCR text vs ground truth and
    invoice/total field-extraction accuracy (fields parsed from the ground
    truth text itself, so no extra annotation format is needed).
    """
    import platform
    from datetime import datetime, timezone
    from pathlib import Path

    from ocr_engine.engines import EngineUnavailable, get_engine
    from ocr_engine.extraction import extract_fields
    from ocr_engine.preprocess import load_image, preprocess_image

    engine = get_engine(engine_name)
    root = Path(dataset_dir)
    images = sorted(
        p for p in root.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
    )
    if limit:
        images = images[:limit]
    pairs = [(img, img.with_suffix(".txt")) for img in images if img.with_suffix(".txt").exists()]
    print(f"Engine: {engine.name} (version {engine.version})", flush=True)
    print(
        f"Run: {datetime.now(timezone.utc).isoformat()} | Python {platform.python_version()} | {platform.platform()}",
        flush=True,
    )
    print(f"Dataset: {root} ({len(pairs)} labelled images)", flush=True)
    if not pairs:
        print("No image/.txt ground-truth pairs found.", flush=True)
        return
    print(f"{'image':<28} {'cer':>7} {'fields':>8} {'sec':>7}", flush=True)
    total_cer = 0.0
    field_hits = 0
    field_total = 0
    for image_path, gt_path in pairs:
        started = time.perf_counter()
        gt_text = gt_path.read_text(encoding="utf-8", errors="replace")
        try:
            processed, _meta = preprocess_image(load_image(image_path))
            ocr_text = engine.run(processed)
        except EngineUnavailable as exc:
            print(f"{image_path.name:<28} ENGINE UNAVAILABLE: {exc}", flush=True)
            return
        except Exception as exc:
            print(f"{image_path.name:<28} FAILED: {type(exc).__name__}: {str(exc)[:80]}", flush=True)
            continue
        elapsed = time.perf_counter() - started
        value_cer = cer(_normalize(gt_text), _normalize(ocr_text))
        gt_fields, _ = extract_fields(gt_text)
        got_fields, _ = extract_fields(ocr_text)
        hits = 0
        comparable = 0
        for field in ("invoice_number", "total"):
            if gt_fields.get(field):
                comparable += 1
                if fi := got_fields.get(field):
                    if str(fi) == str(gt_fields[field]):
                        hits += 1
        field_hits += hits
        field_total += comparable
        total_cer += value_cer
        print(f"{image_path.name:<28} {value_cer:>7.3f} {hits}/{comparable:<6} {elapsed:>7.2f}", flush=True)
    print(
        f"MEAN cer={total_cer / len(pairs):.3f} field_accuracy={field_hits}/{field_total} "
        f"({(field_hits / field_total if field_total else 0):.2f})",
        flush=True,
    )


def run_benchmark(engine_name, samples=1):
    from ocr_engine.engines import EngineUnavailable, get_engine
    from ocr_engine.extraction import extract_fields
    from ocr_engine.preprocess import preprocess_image

    engine = get_engine(engine_name)
    base = render_receipt()
    kinds = ["clean", "blurred", "faded", "lowres", "rotated", "perspective", "shadow", "noisy"]
    print(f"Engine: {engine.name} (version {engine.version})", flush=True)
    print(f"{'variant':<10} {'field_acc':>10} {'cer_total':>10} {'sec/img':>9}", flush=True)
    for kind in kinds:
        correct = 0
        total_fields = 0
        errors = 0.0
        started = time.perf_counter()
        try:
            for _ in range(samples):
                processed, _meta = preprocess_image(degrade(base, kind))
                text = engine.run(processed)
                data, _conf = extract_fields(text)
                for field, expected in GROUND_TRUTH.items():
                    total_fields += 1
                    if str(data.get(field, "")) == expected:
                        correct += 1
                errors += cer(GROUND_TRUTH["total"], str(data.get("total", "")))
        except EngineUnavailable as exc:
            print(f"{kind:<10} ENGINE UNAVAILABLE: {exc}", flush=True)
            return
        except Exception as exc:  # one bad variant must not kill the benchmark
            print(f"{kind:<10} FAILED: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
            continue
        elapsed = time.perf_counter() - started
        print(f"{kind:<10} {correct / max(total_fields, 1):>10.2f} {errors / samples:>10.3f} {elapsed / samples:>9.2f}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default="auto", choices=["auto", "paddle", "tesseract"])
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument(
        "--dataset-dir",
        default="",
        help="Folder of images with same-stem .txt ground truth (SROIE/CORD style). "
        "When set, dataset evaluation replaces the synthetic degradation run.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Max dataset images to evaluate.")
    args = parser.parse_args()
    if args.dataset_dir:
        run_dataset(args.engine, args.dataset_dir, args.limit)
    else:
        run_benchmark(args.engine, args.samples)
