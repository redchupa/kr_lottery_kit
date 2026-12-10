"""Config flow: purchase toggles default on; Companion Worker lives in a collapsed section."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

def test_schema_defaults_without_pension_purchase() -> None:
    pytest.importorskip("homeassistant")
    from homeassistant.helpers import config_validation as cv
    from voluptuous_serialize import convert
    from custom_components.kr_lottery_kit import config_flow as cf

    s = cf._schema({})
    names = {f["name"]: f for f in convert(s, custom_serializer=cv.custom_serializer)}
    assert names["enable_lotto_purchase"]["default"] is True
    assert names["admin_only"]["default"] is False
    for removed in ("enable_pension_purchase", "pension_worker", "pension_worker_url", "pension_worker_token"):
        assert removed not in names
    assert s({})["enable_lotto_purchase"] is True
    assert cf.KrLotteryKitConfigFlow.MINOR_VERSION == 2
