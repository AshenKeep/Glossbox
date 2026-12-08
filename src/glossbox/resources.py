"""The container's memory and CPU limits, read from its cgroup.

docker-compose.yml sets them from GLOSSBOX_MEMORY_LIMIT and GLOSSBOX_CPU_LIMIT
(Docker's mem_limit and cpus). Glossbox only reads them, to log a warning when
the memory limit is lower than recommended and to show them on the admin pages.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("glossbox")

GIB = 1024**3
MINIMUM = 1 * GIB  # without OCR
WITH_OCR = 2 * GIB  # recommended with OCR on

_CGROUP = Path("/sys/fs/cgroup")


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def memory_limit(root: Path = _CGROUP) -> int | None:
    """Bytes, or None when there is no limit (or it can't be read)."""
    value = _read(root / "memory.max")  # cgroup v2
    if value is None:
        value = _read(root / "memory" / "memory.limit_in_bytes")  # cgroup v1
    if not value or not value.isdigit():
        return None
    limit = int(value)
    return None if limit >= 2**60 else limit  # v1 shows "no limit" as a huge number


def cpu_limit(root: Path = _CGROUP) -> float | None:
    """Number of CPUs, or None when there is no limit."""
    value = _read(root / "cpu.max")  # cgroup v2: "<quota> <period>" or "max <period>"
    if value:
        quota, _, period = value.partition(" ")
        if quota.isdigit() and period.isdigit() and int(period):
            return int(quota) / int(period)
        return None
    quota = _read(root / "cpu" / "cpu.cfs_quota_us")  # cgroup v1
    period = _read(root / "cpu" / "cpu.cfs_period_us")
    if quota and period and quota.isdigit() and period.isdigit() and int(period):
        return int(quota) / int(period)
    return None


def size_text(value: int) -> str:
    if value >= GIB:
        return f"{value / GIB:.1f} GB".replace(".0 GB", " GB")
    return f"{value // 1024**2} MB"


def summary(ocr: bool, root: Path = _CGROUP) -> tuple[str, str | None]:
    """(what the limits are, a warning or None)."""
    memory = memory_limit(root)
    cpus = cpu_limit(root)
    parts = [
        f"memory limit {size_text(memory)}" if memory else "no memory limit",
        f"CPU limit {cpus:g}" if cpus else "no CPU limit",
    ]
    text = ", ".join(parts)
    warning = None
    if memory and memory < MINIMUM:
        warning = (
            f"The memory limit ({size_text(memory)}) is below the 1 GB minimum; "
            "scans and covers may fail. Raise GLOSSBOX_MEMORY_LIMIT in .env."
        )
    elif memory and ocr and memory < WITH_OCR:
        warning = (
            f"Reading scanned covers (OCR) is on and the memory limit is {size_text(memory)}; "
            "2 GB is recommended, so OCR running next to a scan doesn't run out of memory. "
            "Raise GLOSSBOX_MEMORY_LIMIT in .env, or set GLOSSBOX_METADATA_OCR=false."
        )
    return text, warning


def log_limits(ocr: bool) -> None:
    if os.name != "posix":
        return
    text, warning = summary(ocr)
    log.info("Container resources: %s", text)
    if warning:
        log.warning(warning)
