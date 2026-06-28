from unittest.mock import MagicMock
import pytest

from app.classes.controllers.users_controller import UsersController


@pytest.fixture
def controller():
    """Instantiates UsersController with mocked dependencies."""
    helper = MagicMock()
    helper.minimum_password_length = 8
    
    users_helper = MagicMock()
    authentication = MagicMock()
    
    return UsersController(helper, users_helper, authentication)


# -----------------------------------------------------------------------------
# Tests for get_user_id_by_api_token
# -----------------------------------------------------------------------------

@pytest.mark.parametrize("token, expected_user_id", [
    ("valid.jwt.token", "42"),
    ("another.valid.token", "99"),
])
def test_get_user_id_by_api_token_success(controller, token, expected_user_id):
    """Should return the user_id when a valid token is provided."""
    # Arrange
    controller.authentication.check_no_iat.return_value = {
        "user_id": expected_user_id,
        "iat": 1716000000,
    }

    # Act
    result = controller.get_user_id_by_api_token(token)

    # Assert
    assert result == expected_user_id
    controller.authentication.check_no_iat.assert_called_once_with(token)


@pytest.mark.parametrize("invalid_token", ["invalid.jwt.token", ""])
def test_get_user_id_by_api_token_invalid_raises(controller, invalid_token):
    """Should raise TypeError when the token is invalid or empty."""
    # Arrange
    controller.authentication.check_no_iat.return_value = None

    # Act & Assert
    with pytest.raises(TypeError):
        controller.get_user_id_by_api_token(invalid_token)


# -----------------------------------------------------------------------------
# Tests for add_user
# -----------------------------------------------------------------------------

def test_add_user_anti_lockout_raises_value_error(controller):
    """Should raise ValueError immediately if the username is 'anti-lockout-user'."""
    # Arrange
    manager_mock = MagicMock()

    # Act & Assert
    with pytest.raises(ValueError, match="Username is not valid"):
        controller.add_user(
            username="anti-lockout-user", 
            manager=manager_mock, 
            password="123"
        )
        
    controller.users_helper.add_user.assert_not_called()


def test_add_user_delegates_with_default_args(controller):
    """Should delegate to users_helper using default optional arguments."""
    # Arrange
    manager_mock = MagicMock()
    controller.users_helper.add_user.return_value = {"status": "success", "user_id": 1}

    # Act
    result = controller.add_user(
        username="valid_user", 
        manager=manager_mock, 
        password="secure_password"
    )

    # Assert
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


def test_add_user_delegates_with_custom_args(controller):
    """Should delegate to users_helper passing custom arguments correctly."""
    # Arrange
    manager_mock = MagicMock()
    controller.users_helper.add_user.return_value = {"status": "success", "user_id": 2}

    # Act
    result = controller.add_user(
        username="admin_user",
        manager=manager_mock,
        password="admin_password",
        email="admin@test.com",
        enabled=False,
        superuser=True,
        theme="dark",
    )

    # Assert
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