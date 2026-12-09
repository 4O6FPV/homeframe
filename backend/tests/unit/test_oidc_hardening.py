"""Two things a sign-in through the provider must hold to (auth/oidc.py, #159).

The key decides the algorithm, not the token: a key the provider publishes for
RS256 does not vouch for a token whose header says PS384, even though the same
key could check it. And two first sign-ins that want the same new username end
with two accounts, or a plain "try again", never with a 500 or with one account
written over the other.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from homeframe.auth import oidc
from homeframe.auth.oidc import Identity, OidcError, OidcSettings
from homeframe.auth.users import UserExists, UserStore
from homeframe.storage.json_store import JsonCollection

ISSUER = "https://id.example.test"
CLIENT_ID = "homeframe"
NONCE = "this-sign-ins-nonce"
KID = "key-1"

RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def keyset(private: Any, **published: Any) -> jwt.PyJWKSet:
    """The provider's JWKS with this one key; `published` is what its JWK adds (`alg`)."""
    is_rsa = isinstance(private, rsa.RSAPrivateKey)
    maker = jwt.algorithms.RSAAlgorithm if is_rsa else jwt.algorithms.ECAlgorithm
    jwk = json.loads(maker.to_jwk(private.public_key()))
    jwk.pop("alg", None)
    return jwt.PyJWKSet.from_dict({"keys": [{**jwk, "kid": KID, "use": "sig", **published}]})


def token(private: Any, algorithm: str) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": "sub-alex-0001", "aud": CLIENT_ID, "iat": now,
              "exp": now + 300, "nonce": NONCE}
    return jwt.encode(claims, private, algorithm=algorithm, headers={"kid": KID})


def validate(signed: str, keys: jwt.PyJWKSet) -> dict[str, Any]:
    return oidc.validate_id_token(signed, keys, issuer=ISSUER, client_id=CLIENT_ID, nonce=NONCE)


# --- the key's published algorithm ---------------------------------------------


def test_a_token_in_the_algorithm_its_key_is_published_for_is_believed() -> None:
    assert validate(token(RSA_KEY, "RS256"), keyset(RSA_KEY, alg="RS256"))["sub"] == "sub-alex-0001"
    assert validate(token(RSA_KEY, "PS384"), keyset(RSA_KEY, alg="PS384"))["sub"] == "sub-alex-0001"


@pytest.mark.parametrize("named", ["RS384", "RS512", "PS256", "PS384"])
def test_a_key_published_for_one_algorithm_vouches_for_no_other(named: str) -> None:
    # Signed with the provider's real key: the signature itself would verify.
    with pytest.raises(OidcError) as refused:
        validate(token(RSA_KEY, named), keyset(RSA_KEY, alg="RS256"))
    assert refused.value.code == "token"
    assert "not the one its signing key is published for" in refused.value.reason


@pytest.mark.parametrize("named", ["RS256", "RS512", "PS256"])
def test_a_key_that_names_no_algorithm_takes_what_its_type_can_do(named: str) -> None:
    assert validate(token(RSA_KEY, named), keyset(RSA_KEY))["sub"] == "sub-alex-0001"


def test_a_curve_without_a_published_algorithm_takes_only_its_own() -> None:
    assert validate(token(EC_KEY, "ES256"), keyset(EC_KEY))["sub"] == "sub-alex-0001"
    # PyJWT will not sign ES384 with a P-256 key, so the header is rewritten:
    # the algorithm is refused for the key before any signature is looked at.
    _header, body, signature = token(EC_KEY, "ES256").split(".")
    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "ES384", "typ": "JWT", "kid": KID}).encode()
    ).rstrip(b"=").decode()
    with pytest.raises(OidcError) as refused:
        validate(f"{header}.{body}.{signature}", keyset(EC_KEY))
    assert "not the one its signing key is published for" in refused.value.reason


def test_the_algorithms_a_key_may_be_named_with() -> None:
    def algorithms(private: Any, **published: Any) -> set[str]:
        return set(oidc._key_algorithms(keyset(private, **published).keys[0]))  # noqa: SLF001

    assert algorithms(RSA_KEY, alg="RS256") == {"RS256"}
    assert algorithms(RSA_KEY) == {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512"}
    assert algorithms(EC_KEY) == {"ES256"}
    assert algorithms(EC_KEY, alg="ES256") == {"ES256"}
    # Published for something its own type cannot do: it vouches for nothing.
    # (PyJWT drops such a key from the set itself; this holds if it ever does not.)
    def stray(**jwk: str) -> set[str]:
        return set(oidc._key_algorithms(SimpleNamespace(_jwk_data=jwk)))  # noqa: SLF001

    assert stray(kty="EC", crv="P-256", alg="RS256") == set()
    assert stray(kty="RSA", alg="ES256") == set()
    assert stray(kty="EC", crv="secp256k1") == set()
    assert stray(kty="oct", alg="HS256") == set()
    # Whatever is published, only what is accepted at all.
    assert algorithms(RSA_KEY, alg="RS256") <= oidc.ALLOWED_ALGORITHMS


# --- two first sign-ins, one username ------------------------------------------


class Boards:
    def get_published(self, _board: str) -> None:
        return None


def house(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(users=UserStore(JsonCollection(tmp_path, "users")), dashboards=Boards())


SETTINGS = OidcSettings(enabled=True, issuer=ISSUER, client_id=CLIENT_ID, adult_groups=["family"])


def person(subject: str) -> Identity:
    return Identity(issuer=ISSUER, subject=subject, groups=["family"], username="alex", name="Alex")


def racing(
    monkeypatch: pytest.MonkeyPatch, ctx: SimpleNamespace, other: Identity, *, times: int
) -> list[str]:
    """Another sign-in takes each username this one picks, just after it is
    picked and before it is written: the race, made to happen every time."""
    pick = oidc._new_user_id  # noqa: SLF001
    taken: list[str] = []

    def picked(users: UserStore, identity: Identity) -> str:
        name = pick(users, identity)
        if len(taken) < times:
            subject = other.key if not taken else f"{other.key}-{len(taken)}"
            users.create_external(name, "The other Alex", oidc_subject=subject)
            taken.append(name)
        return name

    monkeypatch.setattr(oidc, "_new_user_id", picked)
    return taken


def test_the_one_who_loses_the_race_for_a_username_gets_the_next(
    tmp_path: Path, monkeypatch
) -> None:
    ctx = house(tmp_path)
    taken = racing(monkeypatch, ctx, person("sub-other"), times=1)
    result = oidc.resolve_account(ctx, SETTINGS, person("sub-alex"))
    assert taken == ["alex"]
    assert (result.user.id, result.created) == ("alex-2", True)
    assert result.user.oidc_subject == person("sub-alex").key
    # The winner's account is its own still: nothing was written over it.
    winner = ctx.users.get("alex")
    assert winner is not None
    assert (winner.name, winner.oidc_subject) == ("The other Alex", person("sub-other").key)


def test_the_same_person_arriving_twice_is_one_account(tmp_path: Path, monkeypatch) -> None:
    ctx = house(tmp_path)
    alex = person("sub-alex")
    racing(monkeypatch, ctx, alex, times=1)
    result = oidc.resolve_account(ctx, SETTINGS, alex)
    assert (result.user.id, result.created) == ("alex", False)
    assert ctx.users.list_ids() == ["alex"]


def test_losing_every_time_is_a_plain_try_again_not_an_error_of_the_servers(
    tmp_path: Path, monkeypatch
) -> None:
    ctx = house(tmp_path)
    taken = racing(monkeypatch, ctx, person("sub-other"), times=oidc.CREATE_ATTEMPTS)
    with pytest.raises(OidcError) as refused:
        oidc.resolve_account(ctx, SETTINGS, person("sub-alex"))
    assert refused.value.code == "busy"
    assert len(taken) == oidc.CREATE_ATTEMPTS
    # Nobody's account is the loser's.
    assert oidc.find_linked(ctx.users, person("sub-alex").key) is None


def test_only_one_of_many_at_once_gets_a_new_username(tmp_path: Path) -> None:
    users = UserStore(JsonCollection(tmp_path, "users"))
    start = threading.Barrier(8)
    made: list[str] = []
    refused: list[str] = []

    def sign_in(n: int) -> None:
        start.wait()
        try:
            users.create_external("alex", f"Alex {n}", oidc_subject=f"{ISSUER} sub-{n}")
        except UserExists:
            refused.append(f"sub-{n}")
        else:
            made.append(f"sub-{n}")

    threads = [threading.Thread(target=sign_in, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(made) == 1 and len(refused) == 7
    kept = users.get("alex")
    assert kept is not None and kept.oidc_subject == f"{ISSUER} {made[0]}"
    # Still the error it always was, for callers that catch that (api/users.py).
    assert issubclass(UserExists, ValueError)
