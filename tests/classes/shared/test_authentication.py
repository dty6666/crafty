"""
TDD — Authentication.check_no_iat()
Author: João Pedro Araújo De Freitas Lyra (232003661)
Course: FGA0314 — Software Testing (UnB/FGA, 2026.1)

Method developed via TDD:
    def check_no_iat(self, token) -> Optional[Dict[str, Any]]:
        try:
            return jwt.decode(str(token), self.secret, algorithms=["HS256"])
        except PyJWTError as error:
            logger.debug("Error while checking JWT token: ", exc_info=error)
            return None

TDD Cycles:
    Cycle 1 — valid token → returns payload with user_id         (Red → Green)
    Cycle 2 — invalid token → returns None                       (Red → Green)
    Cycle 3 — token with iat=0 → returns payload (no iat check)  (Red → Green → Refactor)

Techniques:
    White-Box — branch coverage of the try/except block
    Equivalence Partitioning — valid / invalid / old-iat token classes
"""

import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import jwt
import pytest

from app.classes.shared.authentication import Authentication

# ── Fixture ───────────────────────────────────────────────────────────────────

SECRET = "test_secret_key_for_unit_tests_only"


@pytest.fixture
def auth():
    """
    Instantiates Authentication with ManagementController and helper mocked,
    injecting a fixed secret for full control over tokens in tests.
    """
    helper = MagicMock()
    helper.random_string_generator.return_value = SECRET

    with patch("app.classes.shared.authentication.ManagementController") as mock_mc:
        # Simulate no key in the database → falls into except → uses random_string_generator
        mock_mc.get_crafty_api_key.side_effect = Exception("no db")
        mock_mc.set_crafty_api_key.return_value = None

        instance = Authentication(helper)
        # Force fixed secret so tokens generated in tests are predictable
        instance.secret = SECRET

    return instance


def make_token(payload: dict, secret: str = SECRET) -> str:
    """Helper: generates a JWT token with an arbitrary payload."""
    return jwt.encode(payload, secret, algorithm="HS256")


# ══════════════════════════════════════════════════════════════════════════════
# CYCLE 1 — valid token → returns payload
# ══════════════════════════════════════════════════════════════════════════════
# Red: test written before any adjustment to the method.
#      Without the correct secret injected, decode would fail with
#      InvalidSignatureError and the method would return None — test failed.
# Green: with the fixed secret injected via fixture, jwt.decode works
#        and returns the dict → test passes.
# Refactor: no refactoring needed (method was already correct).
# ══════════════════════════════════════════════════════════════════════════════


def test_check_no_iat_valid_token_returns_payload(auth):
    """
    Cycle 1 — True branch (happy path)
    Valid token signed with the correct secret → returns dict with user_id.
    Equivalence class: VC1 — valid JWT token.
    """
    token = make_token({"user_id": "42", "iat": int(time.time())})

    result = auth.check_no_iat(token)

    assert result is not None
    assert result["user_id"] == "42"


def test_check_no_iat_returns_full_payload(auth):
    """
    Cycle 1 (second case) — Ensures all payload fields are returned,
    not just user_id. Boundary value: payload with extra field.
    """
    payload = {"user_id": "7", "iat": int(time.time()), "role": "admin"}
    token = make_token(payload)

    result = auth.check_no_iat(token)

    assert result["user_id"] == "7"
    assert result["role"] == "admin"


# ══════════════════════════════════════════════════════════════════════════════
# CYCLE 2 — token with invalid signature → returns None
# ══════════════════════════════════════════════════════════════════════════════
# Red: tested with a token signed with a different secret.
#      Before confirming that except correctly catches PyJWTError,
#      there was uncertainty about whether the exception would propagate —
#      the test validated that the method returns None instead.
# Green: except already caught PyJWTError → returns None → test passed.
# Refactor: no refactoring needed.
# ══════════════════════════════════════════════════════════════════════════════


def test_check_no_iat_wrong_secret_returns_none(auth):
    """
    Cycle 2 — False branch (token with wrong signature)
    Equivalence class: IC1 — token signed with a different secret.
    """
    token = make_token(
        {"user_id": "42", "iat": int(time.time())}, secret="wrong_secret"
    )

    result = auth.check_no_iat(token)

    assert result is None


def test_check_no_iat_malformed_token_returns_none(auth):
    """
    Cycle 2 (second case) — completely malformed token.
    Equivalence class: IC1 — string that is not a JWT.
    """
    result = auth.check_no_iat("this.is.not.a.jwt")

    assert result is None


def test_check_no_iat_empty_string_returns_none(auth):
    """
    Cycle 2 — Lower boundary value: empty string.
    Equivalence class: IC1 — empty token.
    """
    result = auth.check_no_iat("")

    assert result is None


# ══════════════════════════════════════════════════════════════════════════════
# CYCLE 3 — check_no_iat does NOT validate IAT (unlike check())
# ══════════════════════════════════════════════════════════════════════════════
# Red: there was ambiguity — should check_no_iat reject "old" tokens?
#      The name "no_iat" suggests it does NOT verify the iat field.
#      The test was written to specify this behavior before confirming
#      the implementation — revealed that the method accepts any iat, including 0.
# Green: jwt.decode with algorithms=["HS256"] does not validate iat by default → passed.
# Refactor: expected behavior documented as comments in the test code (this block).
# ══════════════════════════════════════════════════════════════════════════════


def test_check_no_iat_does_not_validate_iat_field(auth):
    """
    Cycle 3 — Behavior specification via TDD:
    check_no_iat accepts tokens with iat=0 (very old), because it does NOT
    validate the timestamp — that responsibility belongs to check().
    This is intentional: the method is used to read user_id without
    temporal validity verification.
    """
    token = make_token({"user_id": "55", "iat": 0})

    result = auth.check_no_iat(token)

    assert result is not None
    assert result["user_id"] == "55"


def test_check_no_iat_does_not_raise_on_invalid_token(auth):
    """
    Cycle 3 (second case) — Ensures the method NEVER propagates PyJWTError.
    The caller (get_user_id_by_api_token) expects None, not an unhandled exception.
    """
    # Token with wrong secret generates InvalidSignatureError (subclass of PyJWTError)
    token = make_token({"user_id": "1"}, secret="other_secret")

    # Must not raise any exception
    result = auth.check_no_iat(token)
    assert result is None


"""
TDD — Authentication.check_err()
Author: Yan Santos Rodrigues (241025480)
 
Method developed via TDD:
    def check_err(
        self,
        token,
    ) -> Tuple[Optional[ApiKeys], Dict[str, Any], Dict[str, Any]]:
        # Without this function there would be runtime exceptions like the following:
        # "None" object is not iterable
        output = self.check(token)
        if output is None:
            raise ValueError("Invalid token")
        return output
 
TDD Cycles:
    Cycle 1 — valid token → returns (key, data, user) tuple       (Red → Green)
    Cycle 2 — invalid token (bad signature) → raises ValueError   (Red → Green)
    Cycle 3 — revoked token (iat < valid_tokens_from) → raises    (Red → Green → Refactor)
 
Techniques:
    White-Box — path coverage of check_err and its integration with check()
    Equivalence Partitioning — valid tokens, malformed tokens, revoked tokens
"""

# ══════════════════════════════════════════════════════════════════════════════
# CYCLE 1 — valid token → returns (key, data, user) tuple
# ══════════════════════════════════════════════════════════════════════════════
# Red: check_err wraps check(). Without mocking HelperUsers, check()
#      would fail querying the DB, return None, and check_err would
#      raise ValueError. Test failed.
# Green: Mock HelperUsers to return a valid user with a past
#        valid_tokens_from timestamp. The method returns the expected tuple.
# Refactor: Isolated the DB mocking logic to ensure pure unit testing.
# ══════════════════════════════════════════════════════════════════════════════


@patch("app.classes.shared.authentication.HelperUsers")
def test_check_err_valid_token_returns_tuple(mock_helper_users, auth):
    """
    Cycle 1 — True branch (happy path)
    Valid token signed correctly, user exists, and token is newer than valid_tokens_from.
    Equivalence class: VC1 — fully valid and active token.
    """
    current_time = int(time.time())
    token = make_token({"user_id": "42", "iat": current_time})

    # Mocking the user database response
    past_date = datetime.now(timezone.utc) - timedelta(days=1)
    mock_helper_users.get_user.return_value = {
        "id": "42",
        "valid_tokens_from": past_date.strftime("%Y-%m-%d %H:%M:%S.%f%z"),
    }

    result = auth.check_err(token)

    assert result is not None
    assert len(result) == 3

    key, data, user = result

    assert key is None  # We didn't pass token_id in payload
    assert data["user_id"] == "42"
    assert user["id"] == "42"


# ══════════════════════════════════════════════════════════════════════════════
# CYCLE 2 — token with invalid signature / malformed → raises ValueError
# ══════════════════════════════════════════════════════════════════════════════
# Red: Passing a bad token to check_err should trigger the ValueError.
#      Testing if the exception is correctly raised with the exact message.
# Green: Exception is raised because check() catches PyJWTError and returns None.
# Refactor: Used pytest.raises to elegantly handle the exception check.
# ══════════════════════════════════════════════════════════════════════════════


def test_check_err_wrong_secret_raises_value_error(auth):
    """
    Cycle 2 — Exception path
    Token signed with a wrong secret. check() returns None, check_err raises ValueError.
    Equivalence class: IC1 — token with invalid signature.
    """
    token = make_token(
        {"user_id": "42", "iat": int(time.time())}, secret="wrong_secret"
    )

    with pytest.raises(ValueError, match="Invalid token"):
        auth.check_err(token)


def test_check_err_malformed_token_raises_value_error(auth):
    """
    Cycle 2 (second case) — Malformed string.
    Equivalence class: IC2 — string that is not a JWT.
    """
    with pytest.raises(ValueError, match="Invalid token"):
        auth.check_err("this.is.not.a.jwt")


# ══════════════════════════════════════════════════════════════════════════════
# CYCLE 3 — token iat < valid_tokens_from → raises ValueError
# ══════════════════════════════════════════════════════════════════════════════
# Red: If a user revoked tokens (e.g., changed password), valid_tokens_from
#      is updated. An older token is cryptographically valid, but logically revoked.
#      Before this test, we needed to ensure check() compares iat correctly.
# Green: check() sees iat < valid_tokens_from, returns None. check_err raises.
# Refactor: Handled datetime mock properly to simulate Peewee DB return.
# ══════════════════════════════════════════════════════════════════════════════


@patch("app.classes.shared.authentication.HelperUsers")
def test_check_err_revoked_token_raises_value_error(mock_helper_users, auth):
    """
    Cycle 3 — Logical revocation path.
    Token is cryptographically valid, but its 'iat' is older than the user's
    'valid_tokens_from' date. It must be treated as invalid.
    Equivalence class: IC3 — revoked/expired token logic.
    """
    # Token created 2 days ago
    past_time = int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp())
    token = make_token({"user_id": "99", "iat": past_time})

    # User's tokens are only valid if created after YESTERDAY
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)

    # Testing the path where DB returns a datetime object (as stated in check() comments)
    mock_helper_users.get_user.return_value = {
        "id": "99",
        "valid_tokens_from": yesterday,
    }

    with pytest.raises(ValueError, match="Invalid token"):
        auth.check_err(token)
