from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.common import make_client


class CheckBalanceTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        info = make_client(self.runtime.credentials).balance()
        yield self.create_text_message(info.pop("text"))
        yield self.create_json_message(info)
