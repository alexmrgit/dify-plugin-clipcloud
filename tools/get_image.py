from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from clipcloud_client import ClipCloudError
from tools.common import call_end_from, deadline_from, finish, make_client, now


class GetImageTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        started = now()
        deadline = deadline_from(started, tool_parameters)
        client = make_client(self.runtime.credentials)
        gen_id = str(tool_parameters.get("creation_id") or "").strip()
        if not gen_id:
            raise ClipCloudError("creation_id is empty. Pass the creation_id returned by Generate Image.")
        yield from finish(self, client, gen_id, deadline, call_end_from(started))
