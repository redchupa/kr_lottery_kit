"""Config flow: purchase toggles default on; Companion Worker lives in a collapsed section."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

def test_schema_defaults_and_worker_section() -> None:
    pytest.importorskip("homeassistant")
    from homeassistant.helpers import config_validation as cv
    from voluptuous_serialize import convert
    from custom_components.kr_lottery_kit import config_flow as cf

    s = cf._schema({})
    ser = convert(s, custom_serializer=cv.custom_serializer)
    names = {f["name"]: f for f in ser}
    assert names["enable_lotto_purchase"]["default"] is True
    assert names["enable_pension_purchase"]["default"] is True
    assert names["admin_only"]["default"] is False
    sec = names["pension_worker"]
    assert sec["type"] == "expandable" and sec["expanded"] is False
    out = s({"pension_worker": {}})
    assert out["enable_lotto_purchase"] is True
    assert out["pension_worker"] == {"pension_worker_url": "", "pension_worker_token": ""}
    flat = cf._flatten({"a": 1, "pension_worker": {"pension_worker_url": "http://x:1", "pension_worker_token": "t"}})
    assert flat == {"a": 1, "pension_worker_url": "http://x:1", "pension_worker_token": "t"}
    ser2 = convert(cf._schema({"pension_worker_url": "http://x:1"}), custom_serializer=cv.custom_serializer)
    assert [f for f in ser2 if f["name"] == "pension_worker"][0]["expanded"] is True
