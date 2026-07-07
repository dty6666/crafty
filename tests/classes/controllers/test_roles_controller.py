from unittest.mock import patch
import pytest
from peewee import IntegrityError

from app.classes.controllers.roles_controller import RolesController

# -----------------------------------------------------------------------------
# Tests for get_roleid_by_name
# -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role_name, expected_id",
    [
        ("admin", 1),
        ("moderator", 2),
        ("role_test-01", 10),
    ],
)
@patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
def test_get_roleid_by_name_success(mock_get_roleid, role_name, expected_id):
    """Should return the correct role ID for valid existing roles."""
    # Arrange
    mock_get_roleid.return_value = expected_id

    # Act
    result = RolesController.get_roleid_by_name(role_name)

    # Assert
    assert result == expected_id
    mock_get_roleid.assert_called_once_with(role_name)


@pytest.mark.parametrize(
    "invalid_role",
    [
        "nonexistent_role",
        "invalid_role",
        "Admin",  # Case sensitivity
        "ADMIN",
        "",  # Boundaries
        "a",
        "   ",
        "\t",
        "role_with-special.chars@123",
        None,  # Type validation
    ],
)
@patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
def test_get_roleid_by_name_returns_none_for_invalid_inputs(
    mock_get_roleid, invalid_role
):
    """Should return None for non-existent, invalid, or improperly cased roles."""
    # Arrange
    mock_get_roleid.return_value = None

    # Act
    result = RolesController.get_roleid_by_name(invalid_role)

    # Assert
    assert result is None
    mock_get_roleid.assert_called_once_with(invalid_role)


# -----------------------------------------------------------------------------
# Tests for add_role
# -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role_name, manager, mfa_required, expected_id",
    [
        ("admin", 1, True, 10),
        ("moderator", 2, False, 11),
        ("viewer", None, False, 12),  # Manager is nullable
        ("operator", 3, False, 13),
        ("role_test-01", 4, True, 14),
        ("first_role", 1, True, 1),
    ],
)
@patch("app.classes.controllers.roles_controller.HelperRoles.add_role")
def test_add_role_success(mock_add_role, role_name, manager, mfa_required, expected_id):
    """Should return the new role ID when successfully delegating to HelperRoles."""
    # Arrange
    mock_add_role.return_value = expected_id

    # Act
    result = RolesController.add_role(role_name, manager, mfa_required)

    # Assert
    assert result == expected_id
    mock_add_role.assert_called_once_with(role_name, manager, mfa_required)


@patch("app.classes.controllers.roles_controller.HelperRoles.add_role")
def test_add_role_raises_integrity_error_for_duplicates(mock_add_role):
    """Should propagate IntegrityError when a duplicate role name is added."""
    # Arrange
    mock_add_role.side_effect = IntegrityError(
        "UNIQUE constraint failed: roles.role_name"
    )

    # Act & Assert
    with pytest.raises(IntegrityError, match="UNIQUE constraint failed"):
        RolesController.add_role("admin", 1, True)

    mock_add_role.assert_called_once_with("admin", 1, True)


@pytest.mark.parametrize("invalid_role", ["", "   ", None])
@patch("app.classes.controllers.roles_controller.HelperRoles.add_role")
def test_add_role_propagates_helper_validation_errors(mock_add_role, invalid_role):
    """Should propagate any exceptions raised by the helper (e.g., validation errors on boundary strings)."""
    # Arrange
    mock_add_role.side_effect = Exception("invalid role name")

    # Act & Assert
    with pytest.raises(Exception, match="invalid role name"):
        RolesController.add_role(invalid_role, 1, False)

    mock_add_role.assert_called_once_with(invalid_role, 1, False)


@patch("app.classes.controllers.roles_controller.HelperRoles.add_role")
def test_add_role_propagates_database_exceptions(mock_add_role):
    """Should propagate unexpected database exceptions to the caller."""
    # Arrange
    mock_add_role.side_effect = Exception("database connection lost")

    # Act & Assert
    with pytest.raises(Exception, match="database connection lost"):
        RolesController.add_role("new_role", 1, False)

    mock_add_role.assert_called_once_with("new_role", 1, False)
