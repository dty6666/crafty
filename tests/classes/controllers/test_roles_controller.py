import unittest
from unittest.mock import patch

from app.classes.controllers.roles_controller import RolesController


class TestRolesControllerGetRoleidByName(unittest.TestCase):
    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_01_role_valid_existing(self, mock_helper):
        """
        VC1 (Valid Class): Test if a valid, existing role name returns the correct role ID.
        """
        role_name = "admin"
        expected_role_id = 1
        mock_helper.return_value = expected_role_id

        result = RolesController.get_roleid_by_name(role_name)

        self.assertEqual(result, expected_role_id)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_01b_role_valida_existente_moderator(self, mock_helper):
        """
        VC1 (Valid Class): Test another representative of a valid, existing role to ensure correct ID mapping.
        """
        role_name = "moderator"
        expected_role_id = 2
        mock_helper.return_value = expected_role_id

        result = RolesController.get_roleid_by_name(role_name)

        self.assertEqual(result, expected_role_id)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_02_non_existant_role(self, mock_helper):
        """
        IC1 (Invalid Class): Test if searching for a non-existent role name returns None.
        """
        role_name = "nonexistent_role"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_02b_non_existant_role_variant(self, mock_helper):
        """
        IC1 (Invalid Class): Test another representative of a non-existent role to ensure it returns None.
        """
        role_name = "invalid_role"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_03_role_case_sensitive_uppercase(self, mock_helper):
        """
        IC2 (Invalid Class - Case Sensitivity): Test if searching with an initial uppercase letter for a lowercase role returns None.
        """
        role_name = "Admin"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_03b_role_case_sensitive_all_caps(self, mock_helper):
        """
        IC2 (Invalid Class - Case Sensitivity): Test if searching with an all-caps string for a lowercase role returns None.
        """
        role_name = "ADMIN"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_04_boundary_empty_string(self, mock_helper):
        """
        IC3 (Invalid Class - Boundary): Test if an empty string (minimum boundary length) returns None.
        """
        role_name = ""
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_05_boundary_single_character(self, mock_helper):
        """
        IC4 (Invalid Class - Boundary): Test if a single-character string (minimum boundary + 1) returns None.
        """
        role_name = "a"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_06_boundary_whitespace_spaces(self, mock_helper):
        """
        IC5 (Invalid Class - Boundary): Test if a string containing only blank spaces returns None.
        """
        role_name = "   "
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_06b_boundary_whitespace_tabs(self, mock_helper):
        """
        IC5 (Invalid Class - Boundary): Test if a string containing only tabs returns None.
        """
        role_name = "\t"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_07_type_validation_none_input(self, mock_helper):
        """
        IC6 (Invalid Class - Type Validation): Test the system's robustness when passing a NoneType object instead of a string.
        """
        role_name = None
        mock_helper.return_value = None

        try:
            result = RolesController.get_roleid_by_name(role_name)
            self.assertIsNone(result)
            mock_helper.assert_called_once_with(role_name)
        except TypeError:
            self.fail(
                "NoneType input was not properly validated or handled by the method."
            )

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_08_invalid_special_characters(self, mock_helper):
        """
        IC7 (Invalid Class - Special Characters): Test if a role name with complex special characters returns None.
        """
        role_name = "role_with-special.chars@123"
        mock_helper.return_value = None

        result = RolesController.get_roleid_by_name(role_name)

        self.assertIsNone(result)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_09_valid_existing_role_with_special_characters(self, mock_helper):
        """
        VC2 (Valid Class - Special Characters): Test if an existing role name containing special characters returns the correct role ID.
        """
        role_name = "role_test-01"
        expected_role_id = 10
        mock_helper.return_value = expected_role_id

        result = RolesController.get_roleid_by_name(role_name)

        self.assertEqual(result, expected_role_id)
        mock_helper.assert_called_once_with(role_name)

    @patch("app.classes.controllers.roles_controller.HelperRoles.get_roleid_by_name")
    def test_vc_10_integration_correct_delegation(self, mock_helper):
        """
        Integration Test: Verify that RolesController correctly delegates the call to HelperRoles with the exact arguments.
        """
        role_name = "test_role"
        expected_role_id = 5
        mock_helper.return_value = expected_role_id

        result = RolesController.get_roleid_by_name(role_name)

        mock_helper.assert_called_once_with(role_name)
        self.assertEqual(result, expected_role_id)


if __name__ == "__main__":
    unittest.main()
