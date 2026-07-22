#!/usr/bin/env python3
"""Print the immutable environment key for one plugin root."""

from __future__ import annotations

import hashlib
from pathlib import Path
import platform
import sys
import sysconfig


def main() -> int:
    if len(sys.argv) != 4:
        raise SystemExit(
            "usage: bootstrap-fingerprint.py REQUIREMENTS BOOTSTRAP_FORMAT PLUGIN_ROOT"
        )
    if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
        version = ".".join(map(str, sys.version_info[:3]))
        raise SystemExit(
            f"requires CPython >=3.12, found {sys.implementation.name} {version}"
        )

    requirements = Path(sys.argv[1]).read_bytes()
    bootstrap_format = sys.argv[2].encode()
    plugin_root = str(Path(sys.argv[3]).resolve(strict=True))
    version = (
        f"{sys.version_info.major}.{sys.version_info.minor}."
        f"{sys.version_info.micro}-{sys.version_info.releaselevel}."
        f"{sys.version_info.serial}"
    )
    identity = "\0".join(
        (
            plugin_root,
            sys.implementation.name,
            version,
            str(Path(sys.executable).resolve()),
            str(Path(sys.base_prefix).resolve()),
            platform.system(),
            platform.machine(),
            sysconfig.get_platform(),
            str(sysconfig.get_config_var("SOABI") or ""),
        )
    ).encode()
    digest = hashlib.sha256()
    for part in (requirements, identity, bootstrap_format):
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    print(digest.hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
