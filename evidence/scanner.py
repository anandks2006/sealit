"""Optional self-hosted malware scanning hook (PRD 7.3).

Configure SEALIT_MALWARE_SCANNER_CMD with any command-line scanner that
accepts a file path and exits 0 = clean, 1 = infected (the ClamAV
convention), e.g.::

    SEALIT_MALWARE_SCANNER_CMD=clamscan --no-summary

Unset (the default) means scanning is SKIPPED and recorded as such — the
app never pretends a scan happened. A scanner that errors is reported as
UNAVAILABLE rather than silently passing files.
"""
import logging
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)


def _scanner_command():
    return (getattr(settings, "SEALIT_MALWARE_SCANNER_CMD", "") or "").strip()


def scan_bytes(data: bytes, filename: str = "upload"):
    """Returns (status, detail) with status in SKIPPED/CLEAN/INFECTED/UNAVAILABLE."""
    command = _scanner_command()
    if not command:
        return "SKIPPED", "No malware scanner configured."
    tmp_path = None
    try:
        suffix = Path(filename).suffix.lower() or ".bin"
        root = Path(getattr(settings, "PRIVATE_MEDIA_ROOT", "."))
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root, suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        parts = command.split() + [tmp_path]
        completed = subprocess.run(parts, capture_output=True, timeout=60, check=False)
        if completed.returncode == 0:
            return "CLEAN", ""
        if completed.returncode == 1:
            detail = completed.stdout.decode("utf-8", errors="replace").strip().splitlines()
            return "INFECTED", detail[-1][:200] if detail else "Scanner flagged this file."
        return "UNAVAILABLE", f"Scanner exited {completed.returncode}."
    except Exception as exc:
        logger.warning("Malware scanner failed (%s): %s", type(exc).__name__, exc)
        return "UNAVAILABLE", f"Scanner could not run: {type(exc).__name__}."
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass
