import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from nhafinder import db
from nhafinder.normalize import normalize_chotot

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 14)  # ngày chụp của các tệp mẫu thật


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
