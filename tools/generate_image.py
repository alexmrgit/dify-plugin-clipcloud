from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.common import call_end_from, deadline_from, finish, int_param, make_client, now


class GenerateImageTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        started = now()  # the time budget counts from the start of the call, the POST included
        deadline = deadline_from(started, tool_parameters)
        call_end = call_end_from(started)
        client = make_client(self.runtime.credentials)
        gen_id = client.start(
            prompt=str(tool_parameters.get("prompt") or ""),
            style=str(tool_parameters.get("style") or "HD-HQ"),
            count=int_param(tool_parameters, "count", 1, 1, 10),
            negative_prompt=str(tool_parameters.get("negative_prompt") or ""),
        )
        # The generation exists from here on: finish() never raises, so the creation_id always reaches the output.
        yield from finish(self, client, gen_id, deadline, call_end)
