import time

import jwt
import pytest

from reflexio_agent.models import codex_quota as quota

pytestmark = pytest.mark.unit


def test_weekly_quota_requires_same_account_and_workspace(monkeypatch):
    reset = int(time.time()) + 604800
    bucket = {"secondary": {"resetsAt": reset, "usedPercent": 0, "windowDurationMins": 10080}}
    report = {"accountId": "work", "rateLimitsByLimitId": {"codex": bucket}}
    account = {"email": "a@example.com", "planType": "team"}
    monkeypatch.setattr(quota, "host_reading", lambda refresh: (account, report))
    claims = {
        "sub": "a",
        "email_verified": True,
        "email": account["email"],
        "https://api.openai.com/auth": {"chatgpt_account_id": "work"},
    }
    grant = {"sub": "a", "id_token": jwt.encode(claims, "unused-for-test-signature" * 2)}
    assert quota.matching_limits(grant) == [{"label": "Weekly", "reset": reset, "used": 0}]
    report["accountId"] = "other"
    assert not quota.matching_limits(grant)
    del report["accountId"]
    assert not quota.matching_limits(grant)
    report["accountId"] = "work"
    account["email"] = "another@example.com"
    assert not quota.matching_limits(grant)


def test_provider_quota_excludes_expired_and_model_specific_windows():
    assert not quota.quota_windows({"rateLimits": {"primary": {"resetsAt": 1, "usedPercent": 10}}})
    assert not quota.quota_windows({"rateLimitsByLimitId": {"model": {"secondary": {}}}})


def test_missing_cli_is_cached(monkeypatch):
    monkeypatch.setattr(quota, "_cache", {})
    calls = []

    async def missing():
        calls.append(1)
        raise FileNotFoundError

    monkeypatch.setattr(quota, "_read", missing)
    assert quota.host_reading() == ({}, {})
    assert quota.host_reading() == ({}, {})
    assert len(calls) == 1


def test_explicit_host_meter_can_be_enabled_and_disabled(tmp_path, monkeypatch):
    from reflexio_agent.configuration import settings, setup

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "credential", lambda *args: None)
    monkeypatch.setattr(
        setup,
        "host_reading",
        lambda refresh: (
            {},
            {"rateLimits": {"primary": {"usedPercent": 15, "resetsAt": int(time.time()) + 7200}}},
        ),
    )
    setup.configure("chatgpt", "host_quota", True)
    host = setup.usage_report(settings())["providers"][-1]
    assert host["provider"] == "codex" and host["limits"][0]["used"] == 15
    setup.configure("chatgpt", "host_quota", False)
    assert all(p["provider"] != "codex" for p in setup.usage_report(settings())["providers"])
