import sys
from pathlib import Path

import pytest

# 允许从仓库直接 `pytest backend/src/business/vouchers/tests`，无需安装包。
BACKEND = Path(__file__).resolve().parents[4]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from src.business.vouchers import (  # noqa: E402
    DEVIATION_PERCENT,
    ITEMS_PER_MONTH,
    MONTH_IDS,
    IdempotentSettlement,
    build_requests,
)


@pytest.fixture(scope="session")
def requests():
    return build_requests()


@pytest.fixture()
def settlement():
    return IdempotentSettlement()
