"""
Unit tests for UsersController.get_user_id_by_api_token()
Author: João Pedro Araújo De Freitas Lyra (232003661)
Course: FGA0314 — Software Testing (UnB/FGA, 2026.1)

Techniques: Black-Box (Equivalence Partitioning) +
            White-Box (Branch Coverage)

Method under test:
    def get_user_id_by_api_token(self, token: str) -> str:
        token_data = self.authentication.check_no_iat(token)
        return token_data["user_id"]

Logic:
    - If check_no_iat returns a dict with "user_id", returns the user_id (True branch)
    - If check_no_iat returns None (invalid token), the next line raises TypeError
      because None["user_id"] is not valid (False branch)

Equivalence classes (Black-Box):
    VC1 — valid JWT token   → check_no_iat returns {"user_id": ..., ...} → returns user_id
    IC1 — invalid token     → check_no_iat returns None                  → TypeError
    IC2 — empty token       → check_no_iat returns None                  → TypeError

Branch coverage (White-Box):
    True branch  — token_data is a dict → ["user_id"] access succeeds
    False branch — token_data is None   → TypeError on None["user_id"]
"""

from unittest.mock import MagicMock
import pytest

from app.classes.controllers.users_controller import UsersController

# ── Fixture ───────────────────────────────────────────────────────────────────


@pytest.fixture
def controller():
    """
    Instantiates UsersController with all dependencies mocked.
    Allows testing the method's pure logic without a real database or JWT.
    """
    helper = MagicMock()
    helper.minimum_password_length = 8

    users_helper = MagicMock()
    authentication = MagicMock()

    return UsersController(helper, users_helper, authentication)


# ── VC1: valid token ──────────────────────────────────────────────────────────


def test_get_user_id_by_api_token_valid_token_returns_user_id(controller):
    """
    VC1 — True branch
    check_no_iat returns payload with user_id → method returns the correct user_id.
    """
    controller.authentication.check_no_iat.return_value = {
        "user_id": "42",
        "iat": 1716000000,
    }

    result = controller.get_user_id_by_api_token("valid.jwt.token")

    assert result == "42"
    controller.authentication.check_no_iat.assert_called_once_with("valid.jwt.token")


def test_get_user_id_by_api_token_returns_correct_id_among_multiple_users(controller):
    """
    VC1 — True branch (second representative of the valid class)
    Ensures the returned user_id matches exactly the token passed,
    not a fixed or global value.
    """
    controller.authentication.check_no_iat.return_value = {
        "user_id": "99",
        "iat": 1716000001,
    }

    result = controller.get_user_id_by_api_token("another.valid.token")

    assert result == "99"


# ── IC1: invalid JWT token ────────────────────────────────────────────────────


def test_get_user_id_by_api_token_invalid_token_raises(controller):
    """
    IC1 — False branch
    check_no_iat returns None for a malformed/expired token.
    Accessing None["user_id"] raises TypeError.
    """
    controller.authentication.check_no_iat.return_value = None

    with pytest.raises(TypeError):
        controller.get_user_id_by_api_token("invalid.jwt.token")


# ── IC2: empty token ──────────────────────────────────────────────────────────


def test_get_user_id_by_api_token_empty_string_raises(controller):
    """
    IC2 — False branch (lower boundary value of the string domain)
    An empty token also makes check_no_iat return None.
    """
    controller.authentication.check_no_iat.return_value = None

    with pytest.raises(TypeError):
        controller.get_user_id_by_api_token("")


# ── Delegation check ──────────────────────────────────────────────────────────


def test_get_user_id_by_api_token_delegates_to_authentication(controller):
    """
    Verifies that the method correctly delegates to authentication.check_no_iat
    and does not attempt to decode the token itself.
    """
    controller.authentication.check_no_iat.return_value = {"user_id": "7", "iat": 0}

    controller.get_user_id_by_api_token("some.token")

    controller.authentication.check_no_iat.assert_called_once_with("some.token")