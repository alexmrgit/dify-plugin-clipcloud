"""Shared helpers of the ClipCloud tools."""
from __future__ import annotations

import time
from collections.abc import Generator
from typing import Any

from clipcloud_client import ClipCloud, ClipCloudError, Generation, Image, TransientError, credits_text

# How long one tool call may wait for the images, counted from the start of the call. After that it returns
# status in_progress and the creation_id, and Get Image continues.
# - Dify Cloud runs plugins in serverless mode: the SDK closes a call that sends no output for 300 s.
# - Self-hosted Dify stops a tool call after 600 s (PLUGIN_MAX_EXECUTION_TIMEOUT of the plugin daemon).
# 240 s leaves time for the last check and the downloads inside the smaller limit.
DEFAULT_WAIT = 240
MAX_WAIT = 240
CALL_LIMIT = 285  # hard end of one call, downloads included, below the 300 s serverless limit

STATUS_HELP = {
    "in_progress": "Still generating. Call get_image with this creation_id to wait for the images. "
                   "Do not call generate_image again: that starts and bills a new generation.",
    "error": "The generation may still finish: run get_image with this creation_id later. "
             "Do not start a new generation.",
}


def make_client(credentials: dict[str, Any]) -> ClipCloud:
    return ClipCloud(
        str(credentials.get("route") or "direct"),
        str(credentials.get("api_key") or ""),
        str(credentials.get("base_url") or ""),
    )


def wait_seconds(params: dict[str, Any]) -> int:
    raw = params.get("wait_seconds")
    try:
        value = int(float(raw)) if raw not in (None, "") else DEFAULT_WAIT
    except (TypeError, ValueError):
        raise ClipCloudError("wait_seconds must be a number from 0 to %d." % MAX_WAIT) from None
    return max(0, min(value, MAX_WAIT))


def int_param(params: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    raw = params.get(name)
    try:
        value = int(float(raw)) if raw not in (None, "") else default
    except (TypeError, ValueError):
        raise ClipCloudError("%s must be a number from %d to %d." % (name, low, high)) from None
    if not low <= value <= high:
        raise ClipCloudError("%s must be a number from %d to %d." % (name, low, high))
    return value


def finish(tool: Any, client: ClipCloud, gen_id: str, deadline: float, call_end: float) -> Generator[Any, None, None]:
    """Waits for a generation that already exists and emits the result. Never raises: from here on the
    creation_id must reach the workflow, and a failed node could be retried by Dify and bill a second time."""
    images: list[Image] = []
    note = ""
    try:
        gen = client.wait(gen_id, deadline=deadline)
        if gen.status == "succeeded":
            images, note = client.download(gen, end=call_end)
            if not images:
                gen = Generation(gen_id, "error", temporary=False, message=note)
    except Exception as e:  # noqa: BLE001 - any failure here must still return the id
        reason = str(e) if isinstance(e, ClipCloudError) else "%s: %s" % (type(e).__name__, str(e)[:200])
        if isinstance(e, TransientError):
            gen = Generation(gen_id, "error", message="Could not finish waiting (%s)." % reason.rstrip("."))
        else:
            gen = Generation(gen_id, "error", temporary=False, message="Could not get the result (%s). Check the "
                             "creation_id and the key in the plugin settings." % reason.rstrip("."))
    yield from emit(tool, client, gen, images, note)


def emit(tool: Any, client: ClipCloud, gen: Generation, images: list[Image], note: str = "") -> Generator[Any, None, None]:
    """Turns a generation into Dify messages: image files, a short text, JSON and variables."""
    info: dict[str, Any] = {"status": gen.status, "creation_id": gen.id, "route": client.route}

    if gen.status in STATUS_HELP:
        help_text = STATUS_HELP[gen.status] if gen.status == "in_progress" or gen.temporary else ""
        info["message"] = " ".join(x for x in (gen.message, help_text) if x)
        head = "Still generating." if gen.status == "in_progress" else "No image yet."
        yield tool.create_text_message("%s creation_id: %s\n%s" % (head, gen.id, info["message"]))
    elif gen.status == "failed":
        info["censored"] = gen.censored
        info["message"] = gen.message or "The generation failed."
        yield tool.create_text_message("No image. %s (creation_id: %s)" % (info["message"], gen.id))
    else:
        for img in images:
            yield tool.create_blob_message(img.data, meta={"mime_type": img.mime_type, "filename": img.filename})
        kinds = "/".join(sorted({img.filename.rsplit(".", 1)[-1].upper() for img in images}))
        info["images"] = len(images)
        info["censored"] = gen.censored
        lines = ["%d image%s ready (%s). creation_id: %s" % (len(images), "" if len(images) == 1 else "s", kinds, gen.id)]
        if gen.censored:
            lines.append("The content filter removed %d image%s; they cost nothing." % (gen.censored, "" if gen.censored == 1 else "s"))
        if gen.cost_credits is not None:
            info["cost_credits"] = gen.cost_credits
            lines.append("Cost: %s." % credits_text(gen.cost_credits))
        if gen.free_used:
            info["free_images_used"] = gen.free_used
            lines.append("Free images used: %d." % gen.free_used)
        if gen.cost_usd is not None:
            info["cost_usd"] = gen.cost_usd
            lines.append("Cost: $%s." % gen.cost_usd)
        if gen.message:
            lines.append(gen.message)
        if note:
            lines.append(note)
        info["message"] = " ".join(lines[1:])
        yield tool.create_text_message("\n".join(lines))

    yield tool.create_json_message(info)
    yield tool.create_variable_message("status", info["status"])
    yield tool.create_variable_message("creation_id", gen.id)
    yield tool.create_variable_message("message", info.get("message", ""))


def deadline_from(started: float, params: dict[str, Any]) -> float:
    return started + wait_seconds(params)


def call_end_from(started: float) -> float:
    return started + CALL_LIMIT


def now() -> float:
    return time.monotonic()

