"""
Unit tests for UsersController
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


"""
════════════════════════════════════════════════════════════════
Method: get_user_id_by_api_token(self, token: str) -> str
════════════════════════════════════════════════════════════════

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


"""
════════════════════════════════════════════════════════════════
Method: add_user(self, username, manager, password, ...)
════════════════════════════════════════════════════════════════

    def add_user(
        self,
        username,
        manager,
        password,
        email="default@example.com",
        enabled: bool = True,
        superuser: bool = False,
        theme="default",
    ):
        if username == "anti-lockout-user":
            raise ValueError("Username is not valid")
        return self.users_helper.add_user(
            username, manager, password=password, email=email,
            enabled=enabled, superuser=superuser, theme=theme,
        )

Logic:
    - If username == "anti-lockout-user", raises ValueError immediately (True branch)
    - Otherwise, delegates to users_helper.add_user with all arguments (False branch)

Equivalence classes (Black-Box):
    VC1 — valid username + default args  → delegates to helper with default values
    VC2 — valid username + custom args   → delegates to helper with all custom values
    IC1 — username == "anti-lockout-user"→ raises ValueError, helper not called

Branch coverage (White-Box):
    True branch  — username == "anti-lockout-user" → ValueError raised
    False branch — username != "anti-lockout-user" → delegation to users_helper
"""

# ── IC1: reserved username ────────────────────────────────────────────────────


def test_add_user_raises_value_error_for_anti_lockout_user(controller):
    """
    IC1 — True branch
    The reserved username "anti-lockout-user" must raise ValueError immediately,
    before any call to users_helper.
    """
    with pytest.raises(ValueError) as exc_info:
        controller.add_user(
            username="anti-lockout-user", manager=MagicMock(), password="123"
        )

    assert str(exc_info.value) == "Username is not valid"
    controller.users_helper.add_user.assert_not_called()


# ── VC1: valid username with default arguments ────────────────────────────────


def test_add_user_delegates_to_helper_with_default_args(controller):
    """
    VC1 — False branch
    A valid username with only required arguments must delegate to users_helper
    forwarding all default values (email, enabled, superuser, theme).
    """
    controller.users_helper.add_user.return_value = {"status": "success", "user_id": 1}
    manager_mock = MagicMock()

    result = controller.add_user(
        username="valid_user", manager=manager_mock, password="secure_password"
    )

    assert result == {"status": "success", "user_id": 1}
    controller.users_helper.add_user.assert_called_once_with(
        "valid_user",
        manager_mock,
        password="secure_password",
        email="default@example.com",
        enabled=True,
        superuser=False,
        theme="default",
    )


# ── VC2: valid username with custom arguments ─────────────────────────────────


def test_add_user_delegates_to_helper_with_custom_args(controller):
    """
    VC2 — False branch (second representative of the valid class)
    All optional arguments explicitly provided must be forwarded unchanged
    to users_helper, with no substitution of defaults.
    """
    controller.users_helper.add_user.return_value = {"status": "success", "user_id": 2}
    manager_mock = MagicMock()

    result = controller.add_user(
        username="admin_user",
        manager=manager_mock,
        password="admin_password",
        email="admin@test.com",
        enabled=False,
        superuser=True,
        theme="dark",
    )

    assert result == {"status": "success", "user_id": 2}
    controller.users_helper.add_user.assert_called_once_with(
        "admin_user",
        manager_mock,
        password="admin_password",
        email="admin@test.com",
        enabled=False,
        superuser=True,
        theme="dark",
    )
