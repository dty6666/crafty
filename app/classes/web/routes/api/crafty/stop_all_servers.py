import logging

from peewee import PeeweeException

from app.classes.web.base_api_handler import BaseApiHandler

logger = logging.getLogger(__name__)


class ApiCraftyStopAllServersHandler(BaseApiHandler):
    def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return

        (_, _, _, superuser, user, _) = auth_data

        if not superuser:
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

        running_servers = self.controller.servers.list_running_servers()

        if not running_servers:
            return self.finish_json(
                200,
                {
                    "status": "ok",
                    "data": {
                        "message": "No running servers to stop",
                        "count": 0,
                    },
                },
            )

        # Audit log the bulk action itself
        self.controller.management.add_to_audit_log(
            user["user_id"],
            f"issued stop_all_servers for {len(running_servers)} running server(s)",
            None,
            self.get_remote_ip(),
        )

        # Queue individual stop commands
        successful = 0
        failed = 0
        for server in running_servers:
            try:
                self.controller.management.send_command(
                    user["user_id"],
                    server["id"],
                    self.get_remote_ip(),
                    "stop_server",
                    None,
                )
                successful += 1
            except PeeweeException as e:
                logger.error(f"Failed to queue stop for server {server['id']}: {e}")
                failed += 1

        return self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "message": f"Stopping {successful} server(s)",
                    "count": successful,
                    "failed": failed,
                },
            },
        )
