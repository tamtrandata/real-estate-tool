import json
import os
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from nhafinder import db
from nhafinder.normalize import normalize_chotot

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 14)  # ngày chụp của các tệp mẫu thật


@pytest.fixture(autouse=True)
def no_real_keychain(tmp_path_factory, monkeypatch):
    """TIND-24: khoá đọc được từ Keychain, nên mọi test và máy chủ con của test chỉ thấy một lệnh security giả, rỗng."""
    bin_dir = tmp_path_factory.mktemp("bin")
    security = bin_dir / "security"
    security.write_text("#!/bin/sh\nexit 44\n")
    security.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for name in ("DEEPSEEK_API_KEY", "NHAFINDER_SEARCH_BASE_URL", "NHAFINDER_LLM_BASE_URL",
                 "NHAFINDER_LLM_MODEL", "NHAFINDER_LLM_API_KEY", "NHAFINDER_LLM_PRICES"):
        monkeypatch.delenv(name, raising=False)
    return bin_dir


def load_fixture(name: str, kind: str) -> list[dict]:
    ads = json.loads((FIX / name).read_text())["ads"]
    return [r for r in (normalize_chotot(a, kind) for a in ads) if r]


@pytest.fixture
def con():
    c = db.connect(":memory:")
    yield c
    c.close()


@pytest.fixture
def real_con(con):
    """Cơ sở dữ liệu trong bộ nhớ nạp các tệp mẫu thật của Chợ Tốt (TP.HCM)."""
    for name, kind in [("sale_house.json", "sale"), ("sale_apt.json", "sale"),
                       ("rent_house.json", "rent"), ("rent_apt.json", "rent")]:
        db.upsert_listings(con, load_fixture(name, kind), TODAY)
    return con


@pytest.fixture
def real_df(real_con) -> pd.DataFrame:
    return real_con.execute("SELECT * FROM listings").df()
