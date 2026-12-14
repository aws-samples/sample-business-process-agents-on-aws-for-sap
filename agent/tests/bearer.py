# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""A real RS256 issuer for tests that drive the route: only the two network fetches are
replaced. The refusals themselves are tested with the kit's module, in the platform's
`sap_kit/tests/test_agent_kit.py`.
"""

import json
import time

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from utils import identity

_ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TEST"
_DISCOVERY = f"{_ISSUER}/.well-known/openid-configuration"
_JWKS_URI = f"{_ISSUER}/.well-known/jwks.json"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _sign(claims=None):
    base = {
        "sub": "user-1",
        "iss": _ISSUER,
        "exp": int(time.time()) + 300,
        "client_id": "c",
    }
    return pyjwt.encode(
        {**base, **(claims or {})}, _KEY, algorithm="RS256", headers={"kid": "k1"}
    )


@pytest.fixture
def _issuer(monkeypatch):
    monkeypatch.setenv(identity.RUNTIME_DISCOVERY_ENV, _DISCOVERY)
    monkeypatch.setenv(identity.DELEGATING_CLIENTS_ENV, "machine")
    identity._jwk_client.cache_clear()
    monkeypatch.setattr(
        identity,
        "_oidc_metadata",
        lambda url: {"issuer": _ISSUER, "jwks_uri": _JWKS_URI},
    )
    jwk = json.loads(pyjwt.algorithms.RSAAlgorithm.to_jwk(_KEY.public_key()))
    monkeypatch.setattr(
        pyjwt.PyJWKClient,
        "fetch_data",
        lambda self, *a, **k: {"keys": [{**jwk, "kid": "k1", "alg": "RS256"}]},
    )
    yield
    identity._jwk_client.cache_clear()
