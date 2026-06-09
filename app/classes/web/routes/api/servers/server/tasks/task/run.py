import logging

from app.classes.models.server_permissions import EnumPermissionsServer
from app.classes.web.base_api_handler import BaseApiHandler

logger = logging.getLogger(__name__)


class ApiServersServerTasksTaskRunHandler(BaseApiHandler):
    """API handler for manually triggering a scheduled task to run immediately."""

    def post(self, server_id: str, task_id: str):
        """Queue a scheduled task's action for immediate execution.

        Authenticates the requesting user, verifies they have access to the
        server and hold the SCHEDULE permission, then hands the task off to the
        tasks manager to be queued. The manual run is recorded in the audit log.

        Args:
            server_id: ID of the server the task belongs to.
            task_id: ID of the scheduled task to run.

        Returns:
            A JSON response with status "ok" on success, or a 400 error
            response if the user is unauthorized or the task fails to queue.
        """
        auth_data = self.authenticate_user()
        if not auth_data:
            return

        if server_id not in [str(x["server_id"]) for x in auth_data[0]]:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )

        mask = self.controller.server_perms.get_lowest_api_perm_mask(
            self.controller.server_perms.get_user_permissions_mask(
                auth_data[4]["user_id"], server_id
            ),
            auth_data[5],
        )
        server_permissions = self.controller.server_perms.get_permissions(mask)
        if EnumPermissionsServer.SCHEDULE not in server_permissions:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )

        try:
            self.tasks_manager.run_task_now(
                task_id, auth_data[4]["user_id"], server_id
            )
        except Exception as why:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "RUN_TASK_FAILED",
                    "error_data": str(why),
                },
            )

        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Ran scheduled task {task_id} manually for server {server_id}",
            server_id,
            self.get_remote_ip(),
        )

        return self.finish_json(200, {"status": "ok"})
