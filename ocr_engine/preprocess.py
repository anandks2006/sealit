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


def deskew(gray, max_angle=15.0):
    """Correct small rotations via minimum-area rectangle of thresholded text."""
    coords = np.column_stack(np.where(gray < 200))
    if len(coords) < 100:
        return gray, 0.0
    # np.where gives (row, col) -> convert to (x, y) as float32 for minAreaRect
    points = coords[:, ::-1].astype(np.float32)
    try:
        rect = cv2.minAreaRect(points)
    except cv2.error:
        return gray, 0.0
    angle = rect[-1]
    if angle < -45:
        angle = 90 + angle
    if abs(angle) > max_angle or abs(angle) < 0.3:
        return gray, 0.0
    (cx, cy), _, _ = rect
    matrix = cv2.getRotationMatrix2D((cx, cy), -angle, 1.0)
    rotated = cv2.warpAffine(gray, matrix, gray.shape[::-1], flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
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
