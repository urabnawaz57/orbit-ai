import asyncio
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from backend.api import rules


def test_master_rules_lists_rule_state_for_selected_user():
    catalog = [
        {"rule_id": "CORE-1", "enabled": True},
        {"rule_id": "OPTIONAL-1", "enabled": False},
    ]
    with patch.object(rules, "_master"), \
         patch.object(rules.reg, "disabled_for", return_value=["OPTIONAL-1"]), \
         patch.object(rules._cat, "catalog_list", return_value=catalog):
        result = asyncio.run(rules.master_rules("user-1", request=object()))

    assert result["stats"] == {"total": 2, "active": 1, "disabled": 1}
    assert result["rules"] == catalog


def test_master_rule_toggle_preserves_locked_rules_and_updates_user_setting():
    set_rule = Mock()
    with patch.object(rules, "_master"), \
         patch.object(rules._cat, "catalog_list", return_value=[
             {"rule_id": "OPTIONAL-1"}, {"rule_id": "CORE-1"},
         ]), \
         patch.object(rules._cat, "locked_master_ids", return_value=set()), \
         patch.object(rules.reg, "CORE_RULES", {"CORE-1"}), \
         patch.object(rules.reg, "set_rule", set_rule):
        result = asyncio.run(rules.master_toggle(
            rules.MasterToggleReq(user_id="user-1", rule_id="OPTIONAL-1", enabled=False),
            request=object(),
        ))
        assert result == {"ok": True}
        set_rule.assert_called_once_with("user-1", "OPTIONAL-1", False)

        with pytest.raises(HTTPException) as err:
            asyncio.run(rules.master_toggle(
                rules.MasterToggleReq(user_id="user-1", rule_id="CORE-1", enabled=False),
                request=object(),
            ))
        assert err.value.status_code == 409
