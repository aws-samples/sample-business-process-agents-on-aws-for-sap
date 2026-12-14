# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations: who may subscribe to which run channel.

The channel's Cognito mode admits any pool user who signs in through the app client.
The kit's check (`sap_kit/runs/run_subscribe.py`) holds the floor and the channel grammar;
this use case's `run_hooks.may_follow` holds a pack's channel to the pack's users. Refused
unless the caller is a users-group member on a pack they may see, or on a session channel.
"""

from __future__ import annotations

import importlib
import json
import sys

import pytest
from test_business_operations_api import CONSOLE, LAYER, UC, USERS

KIT_RUNS = UC.parents[1] / "sap_kit" / "runs"
SESSION = "0b6f3c1e-2a4d-4e8f-9c71-5d2e8a9b0c13"
CASE = "ap-k7m2q9x4rt6bw8ncf3jhd5gzpv"


@pytest.fixture
def auth(monkeypatch):
    """The kit's check, imported by its flat name as its Lambda does, on this use case's layer."""
    monkeypatch.setenv("CONSOLE_CLIENT_ID", CONSOLE)
    monkeypatch.setenv("API_ALLOWED_CLIENTS", CONSOLE)
    monkeypatch.setenv("USERS_GROUP", USERS)
    monkeypatch.setenv("RUN_HOOKS", "run_hooks")
    monkeypatch.delenv("GROUP_CLAIMS", raising=False)
    # `ap` is open to every user; `tax` only to its own group.
    monkeypatch.setenv(
        "ENTITLEMENT_MAP", json.dumps({"ap": {}, "tax": {"groups": ["bo-tax"]}})
    )
    monkeypatch.syspath_prepend(str(LAYER))
    monkeypatch.syspath_prepend(str(KIT_RUNS))
    for name in ("run_subscribe", "webapp_api", "run_hooks"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    check = importlib.import_module("run_subscribe")
    hooks = importlib.import_module("run_hooks")
    packs = {
        "ap": {"source": {"short_id": "ap"}},
        "tax": {"source": {"short_id": "tx"}},
    }
    monkeypatch.setattr(hooks.registry, "packs", lambda: packs)
    monkeypatch.setattr(hooks.registry, "refresh_for_request", lambda: None)
    return check


def _sub(path, groups=(USERS,), aud=CONSOLE):
    return {
        "identity": {"sub": "u-1", "groups": list(groups), "claims": {"aud": aud}},
        "info": {"channel": {"path": path}, "operation": "SUBSCRIBE"},
    }


@pytest.mark.parametrize("path", ["/runs/ap/*", f"/runs/ap/{CASE}", f"/runs/{SESSION}"])
def test_a_user_may_follow_a_visible_pack_and_their_session(auth, path):
    assert auth.handler(_sub(path), None) is None


@pytest.mark.parametrize("path", ["/runs/ap/*", f"/runs/{SESSION}"])
def test_a_pool_user_outside_the_users_group_is_refused(auth, path):
    assert auth.handler(_sub(path, groups=()), None) == auth.REFUSED
    assert auth.handler(_sub(path, groups=("other-tenant",)), None) == auth.REFUSED


def test_another_clients_token_is_refused(auth):
    assert auth.handler(_sub("/runs/ap/*", aud="other-client"), None) == auth.REFUSED


def test_a_pack_the_caller_may_not_see_is_refused(auth):
    assert auth.verdict(_sub("/runs/tx/*")) == auth.REFUSED
    assert auth.verdict(_sub("/runs/tx/*", groups=(USERS, "bo-tax"))) is None


@pytest.mark.parametrize(
    "path",
    [
        "/runs/*",  # every run, every pack: what the app used to ask for
        "/runs/zz/*",  # a short id no published pack has
        f"/runs/tx/{CASE}",  # a case filed under a pack it does not belong to
        "/runs/ap/*/x",
        f"/runs/{CASE}",  # a case id is guessable, so it is never a session key
        "/runs/not-a-session",
        f"//runs/ap/{CASE}",
        "/runs/ap/*/",
        "",
    ],
)
def test_everything_else_is_refused(auth, path):
    groups = (USERS, "bo-tax")
    assert auth.verdict(_sub(path, groups=groups)) == auth.REFUSED


def test_a_published_pack_missing_from_the_entitlement_map_is_refused(
    auth, monkeypatch
):
    # `zz` is in the registry but the map has no entry for it: not published to anyone.
    hooks = sys.modules["run_hooks"]
    packs = {"zz": {"source": {"short_id": "zz"}}}
    monkeypatch.setattr(hooks.registry, "packs", lambda: packs)
    assert auth.verdict(_sub("/runs/zz/*", groups=(USERS, "bo-tax"))) == auth.REFUSED
    assert auth.verdict(_sub(f"/runs/zz/zz-{CASE[3:]}")) == auth.REFUSED


def test_an_unreadable_registry_refuses_rather_than_opens(auth, monkeypatch, capsys):
    hooks = sys.modules["run_hooks"]

    def unavailable():
        raise hooks.registry.RegistryUnavailable("down")

    monkeypatch.setattr(hooks.registry, "packs", unavailable)
    assert auth.handler(_sub("/runs/ap/*"), None) == auth.REFUSED
    assert "may_follow failed: RegistryUnavailable" in capsys.readouterr().out


def test_a_direct_mode_token_follows_by_its_app_and_its_roles(auth, monkeypatch):
    # An Entra access token: the app client in `azp`, the groups in `roles`.
    monkeypatch.setenv("GROUP_CLAIMS", "roles")
    claims = {"azp": CONSOLE, "aud": "api://platform", "roles": [USERS]}
    event = {
        "identity": {"sub": "u-1", "claims": claims},
        "info": {"channel": {"path": "/runs/ap/*"}, "operation": "SUBSCRIBE"},
    }
    assert auth.verdict(event) is None
    claims["roles"] = []
    assert auth.verdict(event) == auth.REFUSED
