"""OpenCV preprocessing pipeline (PRD 4.6.2/4.6.3).

Every operation is a small, independently testable function over numpy
arrays. The uploaded original is never modified; callers keep the original
file and only consume the returned OCR-ready variant + metadata.
"""
import cv2
import numpy as np


def to_grayscale(image):
    if image is None:
        raise ValueError("image is None")
    if len(image.shape) == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def assess_quality(gray):
    """Cheap, honest quality indicators. Low quality never rejects a document;
    it only produces warnings for the reviewer (PRD 4.6.3)."""
    height, width = gray.shape[:2]
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(gray.mean())
    contrast = float(gray.std())
    warnings = []
    if max(height, width) < 800:
        warnings.append("Low resolution — text may be hard to read.")
    if blur_score < 40:
        warnings.append("Image looks blurred — OCR accuracy may suffer.")
    if brightness < 60:
        warnings.append("Image is dark — consider retrying with enhanced contrast.")
    if brightness > 200:
        warnings.append("Image is very bright/washed out.")
    if contrast < 25:
        warnings.append("Low contrast — preprocessing will be applied.")
    return {
        "width": int(width),
        "height": int(height),
        "blur_score": round(blur_score, 2),
        "brightness": round(brightness, 2),
        "contrast": round(contrast, 2),
        "warnings": warnings,
    }


def _order_quad(points):
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = points.reshape(4, 2).astype(np.float32)
    ordered = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).ravel()
    ordered[0] = pts[np.argmin(s)]
    ordered[2] = pts[np.argmax(s)]
    ordered[1] = pts[np.argmin(diff)]
    ordered[3] = pts[np.argmax(diff)]
    return ordered


def warp_document(gray):
    """Perspective-correct a photographed document when a strong quadrilateral
    page boundary is detectable. Returns (image, applied_bool); on any doubt
    the original is returned unchanged (never makes OCR worse by guessing).

    This is what straightens a receipt photographed at an angle, where
    deskew (rotation only) is not enough.
    """
    try:
        height, width = gray.shape[:2]
        scale = 1.0
        small = gray
        if max(width, height) > 900:
            scale = 900 / max(width, height)
            small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        blurred = cv2.medianBlur(small, 5)
        edges = cv2.Canny(blurred, 50, 150)
        contours, _hierarchy = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return gray, False
        contour = max(contours, key=cv2.contourArea)
        area_fraction = cv2.contourArea(contour) / float(small.shape[0] * small.shape[1])
        if area_fraction < 0.35:
            return gray, False
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        if len(approx) != 4:
            return gray, False
        quad = _order_quad(approx)
        if scale != 1.0:
            quad = quad / scale
        (tl, tr, br, bl) = quad
        out_width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
        out_height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
        if out_width < 100 or out_height < 100:
            return gray, False
        destination = np.array(
            [[0, 0], [out_width - 1, 0], [out_width - 1, out_height - 1], [0, out_height - 1]],
            dtype=np.float32,
        )
        matrix = cv2.getPerspectiveTransform(quad, destination)
        warped = cv2.warpPerspective(gray, matrix, (out_width, out_height), borderMode=cv2.BORDER_REPLICATE)
        return warped, True
    except cv2.error:
        return gray, False


def _text_mask(gray, width=480):
    """Dark text pixels on the paper, on a small copy (angle search needs no detail)."""
    scale = min(1.0, width / gray.shape[1])
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    # Paper = biggest bright blob, so a dark table doesn't count as "text".
    _, bright = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(bright)
    paper = np.zeros_like(bright)
    if count > 1:
        paper[labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))] = 255
    paper = cv2.erode(paper, np.ones((9, 9), np.uint8))
    text = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 12)
    return cv2.bitwise_and(text, paper)


def estimate_text_angle(gray):
    """Degrees (-45..45] the text lines are tilted, by maximising row-profile
    variance over rotations (coarse 2 deg, then 0.25 deg). 0.0 if too little text."""
    mask = _text_mask(gray)
    if cv2.countNonZero(mask) < 150:
        return 0.0
    # Pad to a square so rotating by any angle keeps all text in view.
    side = max(mask.shape)
    canvas = np.zeros((side, side), np.uint8)
    canvas[: mask.shape[0], : mask.shape[1]] = mask
    canvas = cv2.resize(canvas, (240, 240), interpolation=cv2.INTER_AREA)

    def score(angle):
        m = cv2.getRotationMatrix2D((120, 120), angle, 1.0)
        rows = cv2.warpAffine(canvas, m, (240, 240)).sum(axis=1, dtype=np.float32)
        return float(np.var(np.diff(rows)))  # sharp line/gap edges => high

    # Only +-45 deg: telling a page that is 90 deg off from dense text by line
    # structure alone is unreliable, and OCRia handles 90/180 turns itself.
    coarse = max(range(-44, 46, 2), key=score)
    return float(max((coarse + d / 4 for d in range(-8, 9)), key=score))


def deskew(gray, max_angle=45.0):
    """Straighten text lines (any tilt up to max_angle) on a canvas big enough to keep the page."""
    angle = estimate_text_angle(gray)
    if abs(angle) > max_angle or abs(angle) < 0.5:
        return gray, 0.0
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    matrix[0, 2] += nw / 2 - w / 2
    matrix[1, 2] += nh / 2 - h / 2
    rotated = cv2.warpAffine(gray, matrix, (nw, nh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return rotated, float(angle)


def enhance_contrast(gray):
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(gray)


def denoise(gray):
    return cv2.medianBlur(gray, 3)


def threshold_variant(gray):
    return cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10
    )


def upscale_if_small(gray, min_width=1200):
    height, width = gray.shape[:2]
    if width >= min_width:
        return gray, 1.0
    scale = min_width / float(width)
    resized = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return resized, scale


def preprocess_image(image, options=None):
    """Full pipeline. Returns (processed_gray, metadata). Options may disable
    individual steps — the review screen offers retry with other options."""
    options = options or {}
    operations = []
    gray = to_grayscale(image)
    operations.append("grayscale")
    quality_before = assess_quality(gray)

    if options.get("warp", True):
        gray, warped = warp_document(gray)
        if warped:
            operations.append("perspective_warp")

    if options.get("deskew", True):
        gray, angle = deskew(gray)
        if angle:
            operations.append(f"deskew:{angle:.2f}deg")

    if options.get("denoise", True):
        gray = denoise(gray)
        operations.append("median_denoise")

    if options.get("contrast", True):
        gray = enhance_contrast(gray)
        operations.append("clahe_contrast")

    scale = 1.0
    if options.get("upscale", True):
        gray, scale = upscale_if_small(gray)
    if scale != 1.0:
        operations.append(f"upscale:{scale:.2f}x")

    if options.get("threshold", True):
        gray = threshold_variant(gray)
        operations.append("adaptive_threshold")

    metadata = {
        "operations": operations,
        "quality_before": quality_before,
        "quality_after": assess_quality(gray),
        "options": options,
    }
    return gray, metadata


def load_image(path):
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Could not read image file: {path}")
    return image
