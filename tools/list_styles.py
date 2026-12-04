from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.common import make_client


class ListStylesTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        client = make_client(self.runtime.credentials)
        styles = client.styles()
        lines = []
        for s in styles:
            price = ""
            if "credits_per_image" in s:
                price = ", %g credits ($%.4f) per image" % (s["credits_per_image"], s["usd_per_image"])
            elif "usd_per_image" in s:
                price = ", $%s per image" % s["usd_per_image"]
            lines.append("%s: %sx%s, %s%s" % (s["name"], s["width"], s["height"], s["note"], price))
        if client.route == "apify":
            lines.append("Prices on Apify: see the actor page https://apify.com/cliplabs/clipcloud-image-generator")
        yield self.create_text_message("\n".join(lines))
        yield self.create_json_message({"styles": styles})
