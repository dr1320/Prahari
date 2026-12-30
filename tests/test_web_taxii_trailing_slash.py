"""TAXII 2.1 routes require trailing slashes and must not be 308-stripped by Next.js.

FastAPI mounts TAXII 2.1 endpoints with canonical trailing slashes
(``/api/v1/taxii2/``, ``.../objects/``, ``.../manifest/``). Next.js's default
trailing-slash redirect emits ``308 Permanent Redirect`` stripping the slash
before ``rewrites()`` runs, causing a 308 <-> 307 redirect conflict when a
TAXII client queries through the console origin.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_web_next_config_skips_trailing_slash_redirect() -> None:
    text = (ROOT / "apps" / "web" / "next.config.js").read_text(encoding="utf-8")
    assert re.search(r"skipTrailingSlashRedirect\s*:\s*true", text), (
        "apps/web/next.config.js must set skipTrailingSlashRedirect: true so TAXII 2.1 "
        "trailing-slash URLs reach the API rewrite without a 308 redirect loop"
    )
    assert "/api/v1/taxii2/" in text and "/api/v1/taxii2/:path*/" in text, (
        "apps/web/next.config.js must explicitly rewrite trailing-slash TAXII 2.1 routes before the /api/v1/:path* catch-all"
    )
