"""Shareable passport sections (PRD 4.11). Single source of truth."""

SECTIONS = [
    ("identity", "Product identity"),
    ("image", "Product image"),
    ("identifiers", "Identifiers (serial / IMEI / barcode)"),
    ("acquisition", "Acquisition information"),
    ("purchase", "Purchase details"),
    ("documents", "Selected documents"),
    ("warranty", "Warranty details"),
    ("service", "Service history"),
    ("ownership", "Ownership history"),
]

SECTION_KEYS = [key for key, _ in SECTIONS]
