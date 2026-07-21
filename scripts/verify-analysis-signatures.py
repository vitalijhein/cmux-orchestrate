#!/usr/bin/env python3
"""Online maintainer verification for pinned OpenGrep Sigstore assets."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def download(url: str) -> bytes:
    with urlopen(url, timeout=120) as response:
        return response.read()


def main() -> int:
    cosign = shutil.which("cosign")
    if cosign is None:
        raise SystemExit("cosign is required for online signature verification")
    manifest = json.loads((ROOT / "scripts/analysis-tools.lock.json").read_text())
    signatures = json.loads((ROOT / "scripts/analysis-signatures.lock.json").read_text())
    verified: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="cmux-analysis-signatures-") as raw_tmp:
        tmp = Path(raw_tmp)
        for platform in manifest["platforms"].values():
            artifact = next(item for item in platform["artifacts"] if item["tool"] == "opengrep")
            asset = artifact["url"].rsplit("/", 1)[1]
            if asset in verified:
                continue
            metadata = signatures["assets"].get(asset)
            if metadata is None:
                raise SystemExit(f"missing signature lock for {asset}")
            binary = download(artifact["url"])
            signature = download(artifact["url"] + ".sig")
            certificate_encoded = download(artifact["url"] + ".cert")
            expected = {
                "binary": artifact["sha256"],
                "signature": metadata["signature_sha256"],
                "certificate": metadata["certificate_sha256"],
            }
            actual = {
                "binary": hashlib.sha256(binary).hexdigest(),
                "signature": hashlib.sha256(signature).hexdigest(),
                "certificate": hashlib.sha256(certificate_encoded).hexdigest(),
            }
            if actual != expected:
                raise SystemExit(f"signature asset digest mismatch for {asset}")
            binary_path = tmp / asset
            signature_path = tmp / f"{asset}.sig"
            certificate_path = tmp / f"{asset}.pem"
            binary_path.write_bytes(binary)
            signature_path.write_bytes(signature)
            certificate_path.write_bytes(base64.b64decode(certificate_encoded, validate=True))
            subprocess.run(
                [
                    cosign, "verify-blob", str(binary_path),
                    "--signature", str(signature_path),
                    "--certificate", str(certificate_path),
                    "--certificate-identity", signatures["certificate_identity"],
                    "--certificate-oidc-issuer", signatures["certificate_oidc_issuer"],
                ],
                check=True,
            )
            verified.add(asset)
    if verified != set(signatures["assets"]):
        raise SystemExit("signature lock contains an unused OpenGrep asset")
    print(f"OpenGrep signatures verified: {len(verified)} assets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
