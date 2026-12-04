"""Small ClipCloud client used by the Dify tools.

ClipCloud is ClipLabs' own text-to-image service. One POST starts a generation, then GET
requests check it until the image links are ready. Three ways to pay, same result:

- direct:     https://clipcloud.clipai.pro, header "Authorization: Bearer clip-...".
- api_market: https://prod.api.market/api/v1/cliplabs/clipcloud, header "x-api-market-key".
- apify:      the Apify actor cliplabs/clipcloud-image-generator, header "Authorization: Bearer <Apify token>".

Rules kept on every route:
- the request that starts a generation is sent once and never repeated automatically
  (a repeat can start and bill a second generation);
- checking a generation is free and is repeated on temporary errors;
- image links are temporary, so images are downloaded right away.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Optional
from urllib.parse import quote

import requests

VERSION = "0.1.0"
USER_AGENT = "clipcloud-dify/" + VERSION

DIRECT_BASE = "https://clipcloud.clipai.pro"
MIRROR_BASE = "https://clipcloud-rumirror.clipai.pro"
DIRECT_BASES = (DIRECT_BASE, MIRROR_BASE)
API_MARKET_BASE = "https://prod.api.market/api/v1/cliplabs/clipcloud"
APIFY_BASE = "https://api.apify.com/v2"
APIFY_ACTOR = "cliplabs~clipcloud-image-generator"

PANEL_URL = "https://clipcloud.cliplabs.top/panel/"
PRICING_URL = "https://clipcloud.cliplabs.top/pricing/"
CREDIT_USD = 0.0025

ROUTES = ("direct", "api_market", "apify")
DEFAULT_STYLE = "HD-HQ"
MAX_COUNT = 10
MAX_PROMPT = 2000
POLL_SECONDS = 30          # the direct API asks to check about every 30 seconds
POST_TIMEOUT = 60          # under load ClipCloud may hold the answer to a POST for 18-35 s
MIN_TIMEOUT = 10           # shortest timeout of a check request near the end of the time budget
DOWNLOAD_TIMEOUT = 60
NOT_FOUND_LIMIT = 3        # "not found" answers in a row before a wait gives up (single 500s happen for valid ids)

# name: (credits per image on the direct route, width, height, short note)
STYLES: dict[str, tuple[float, int, int, str]] = {
    "lowquality": (0.2, 512, 512, "draft, fastest and cheapest"),
    "standard-512": (0.3, 512, 512, "basic quality, small"),
    "standard": (0.7, 1024, 1024, "fast, simple scenes"),
    "smallHQ": (0.8, 512, 512, "high quality, small"),
    "HD-HQ": (1.9, 1024, 1024, "high quality, square, good default"),
    "FullHD-HQ-h": (3.8, 1536, 1024, "best quality, horizontal"),
    "FullHD-HQ-v": (3.4, 1024, 1536, "best quality, vertical"),
    "standard-2": (1.7, 1280, 832, "alternative model, wide"),
    "standard-2-FullHD": (3.2, 1536, 1024, "alternative model, wide Full HD"),
    "photorealistic-1": (2.9, 1280, 1024, "realistic photo"),
    "photo-horizontal": (3.4, 2560, 1408, "large wide photo, landscapes"),
    "photo-portrait": (1.8, 896, 1152, "portrait photo of a person"),
    "anime": (2.1, 1024, 1024, "anime"),
    "graffiti": (0.8, 1216, 832, "graffiti on a wall"),
    "illustration": (0.7, 1024, 1024, "book illustration"),
    "oldphoto": (2.3, 1024, 1024, "vintage photo"),
    "baroque": (1.6, 1024, 1024, "baroque painting"),
    "aquarelle": (1.6, 1024, 1024, "watercolor"),
    "pixel-art": (2.4, 1024, 1024, "pixel art"),
    "pop-art": (1.9, 1024, 1024, "pop art poster"),
    "pop-art-512": (1.4, 512, 512, "pop art, small"),
    "neon-lines": (1.6, 1152, 896, "neon line art on black"),
    "neon-noir": (0.7, 1024, 1024, "dark scenes lit by neon"),
    "tilt-shift": (2.4, 1024, 1024, "miniature effect, best from above"),
    "HQ-768-512-h": (0.9, 768, 512, "high quality, horizontal"),
    "HQ-832-448-h": (0.9, 832, 448, "high quality, horizontal"),
    "HQ-832-640-h": (1.0, 832, 640, "high quality, horizontal"),
    "HQ-1024-640-h": (1.1, 1024, 640, "high quality, horizontal"),
    "HQ-1200-640-h": (1.5, 1216, 640, "high quality, horizontal"),
    "HQ-1280-720-h": (1.9, 1280, 768, "high quality, horizontal"),
    "HQ-1920-1024-h": (6.3, 1920, 1024, "high quality, horizontal, upscaled, slow"),
    "HQ-4K-h": (5.8, 3840, 2048, "4K horizontal, upscaled, slow"),
    "HQ-512-768-v": (0.9, 512, 768, "high quality, vertical"),
    "HQ-640-1024-v": (1.1, 640, 1024, "high quality, vertical"),
    "HQ-1024-1920-v": (5.0, 1024, 1920, "high quality, vertical, upscaled, slow"),
}
_STYLE_KEYS = {k.lower(): k for k in STYLES}


class ClipCloudError(Exception):
    """An error whose text is safe and useful to show to the user."""


class TransientError(ClipCloudError):
    """A temporary problem (network, 429, 5xx). The generation may still be fine."""


class NotFoundNow(TransientError):
    """ClipCloud did not find the generation this time (500, or 404 on the direct route)."""


def usd(credits: float) -> str:
    """Dollars, rounded half up: 1.9 credits -> "$0.0048"."""
    value = Decimal(str(credits)) * Decimal(str(CREDIT_USD))
    step = Decimal("0.01") if value >= 1 else Decimal("0.0001")
    return "$" + str(value.quantize(step, rounding=ROUND_HALF_UP))


def credits_text(credits: float) -> str:
    return "%g credits (%s)" % (round(credits, 2), usd(credits))


def find_style(name: str) -> str:
    key = _STYLE_KEYS.get((name or "").strip().lower())
    if not key:
        raise ClipCloudError("Unknown style %r. Use one of: %s." % (name, ", ".join(STYLES)))
    return key


@dataclass
class Generation:
    """State of one generation. id is a creation_id (direct, api.market) or an Apify run id."""

    id: str
    status: str                       # in_progress, succeeded, failed, error (see tools/common.py)
    urls: list[str] = field(default_factory=list)
    censored: int = 0
    message: str = ""
    cost_credits: Optional[float] = None   # direct route, paid balance
    free_used: Optional[int] = None        # direct route, free images used
    cost_usd: Optional[float] = None       # api.market route
    temporary: bool = True                 # status error only: the cause may pass, so waiting again can help


@dataclass
class Image:
    data: bytes
    mime_type: str
    filename: str


def _json(res: requests.Response) -> dict[str, Any]:
    try:
        body = res.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {"data": body}


def _clean(message: Any) -> str:
    text = str(message or "").replace("​", "").strip()
    if text.lower().startswith("error!"):
        text = text[6:].strip()
    return text[:400]


class ClipCloud:
    def __init__(self, route: str, key: str, base_url: str = "", session: Optional[requests.Session] = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        route = (route or "direct").strip()
        if route not in ROUTES:
            raise ClipCloudError("Unknown route %r. Use direct, api_market or apify." % route)
        key = (key or "").strip()
        if not key:
            raise ClipCloudError(self._key_hint(route, "The key is empty."))
        self.route = route
        self.key = key
        self.http = session or requests.Session()
        self.sleep = sleep
        self.clock = clock
        if route == "direct":
            self.base = (base_url or "").strip().rstrip("/") or DIRECT_BASE
            if self.base not in DIRECT_BASES:
                raise ClipCloudError("Base URL must be %s or the mirror %s." % DIRECT_BASES)
        elif route == "api_market":
            self.base = API_MARKET_BASE
        else:
            self.base = APIFY_BASE

    # ----- low level -----

    @staticmethod
    def _key_hint(route: str, prefix: str) -> str:
        if route == "direct":
            return prefix + " Use a ClipCloud API key (starts with clip-). Get one free in the web panel " \
                + PANEL_URL + " or in the Telegram bot @clipcloudbot."
        if route == "api_market":
            return prefix + " Use your api.market API key (the x-api-market-key) and subscribe to ClipCloud on api.market."
        return prefix + " Use your Apify API token (Apify Console > Settings > API & Integrations)."

    def _headers(self) -> dict[str, str]:
        h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if self.route == "api_market":
            h["x-api-market-key"] = self.key
        else:
            h["Authorization"] = "Bearer " + self.key
        return h

    def _request(self, method: str, url: str, timeout: float, **kw: Any) -> requests.Response:
        try:
            return self.http.request(method, url, headers=self._headers(), timeout=timeout, **kw)
        except requests.Timeout as e:
            raise TransientError("ClipCloud did not answer in time.") from e
        except requests.RequestException as e:
            raise TransientError("Could not reach %s (%s)." % (url.split("/")[2], type(e).__name__)) from e

    def _fail(self, res: requests.Response, body: dict[str, Any], what: str) -> ClipCloudError:
        status = res.status_code
        err = body.get("error")
        if isinstance(err, dict):
            msg = _clean(err.get("message") or err.get("type"))
        else:
            msg = _clean(body.get("message") or err)
        if status in (401, 403):
            return ClipCloudError(self._key_hint(self.route, "The key was not accepted (%s%s)." % (status, ": " + msg if msg else "")))
        if self.route == "api_market" and status == 400 and "x-api-market-key" in msg.lower():
            return ClipCloudError(self._key_hint(self.route, "Check the key for api.market."))
        if status == 400 and ("not enough" in msg.lower() or "balance" in msg.lower()):
            return ClipCloudError("Not enough balance. Top up in the ClipCloud web panel " + PANEL_URL
                                  + " or in @clipcloudbot, or wait for tomorrow's 25 free images.")
        if status == 402:
            return ClipCloudError("Not enough balance on your %s account. %s" % ("Apify" if self.route == "apify" else "api.market", msg))
        if status == 429 or status >= 500:
            return TransientError("%s: ClipCloud is busy (%s). %s" % (what, status, msg))
        return ClipCloudError("%s: %s%s" % (what, status, ", " + msg if msg else ""))

    # ----- account and styles -----

    def check_key(self) -> None:
        """Cheap request that fails with a clear error when the key is wrong. Starts nothing."""
        if self.route == "direct":
            self.balance()
        elif self.route == "api_market":
            res = self._request("GET", self.base + "/api/styles", 30)
            if res.status_code != 200:
                raise self._fail(res, _json(res), "Key check failed")
        else:
            res = self._request("GET", APIFY_BASE + "/users/me", 30)
            if res.status_code != 200:
                raise self._fail(res, _json(res), "Apify token check failed")

    def balance(self) -> dict[str, Any]:
        if self.route == "direct":
            res = self._request("GET", self.base + "/api/users/mybalance", 30)
            body = _json(res)
            if res.status_code != 200 or "balance" not in body:
                raise self._fail(res, body, "Could not read the balance")
            credits = float(body.get("balance") or 0)
            free = int(body.get("free_balance") or 0)
            return {
                "route": "direct",
                "balance_credits": credits,
                "balance_usd": round(credits * CREDIT_USD, 2),
                "free_images_left_today": free,
                "text": "Balance: %s. Free images left today: %d. Top up: %s" % (credits_text(credits), free, PANEL_URL),
            }
        if self.route == "apify":
            res = self._request("GET", APIFY_BASE + "/users/me/limits", 30)
            body = _json(res)
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            if res.status_code != 200 or not data:
                raise self._fail(res, body, "Could not read Apify usage")
            used = (data.get("current") or {}).get("monthlyUsageUsd")
            limit = (data.get("limits") or {}).get("maxMonthlyUsageUsd")
            text = "Apify usage this month: $%s" % (round(used, 4) if isinstance(used, (int, float)) else "?")
            if isinstance(limit, (int, float)):
                text += " of $%s." % round(limit, 2)
            return {"route": "apify", "monthly_usage_usd": used, "monthly_limit_usd": limit, "text": text}
        return {
            "route": "api_market",
            "text": "api.market keeps the balance and usage of your subscription. See your api.market dashboard.",
        }

    def styles(self) -> list[dict[str, Any]]:
        """All styles with size and price per image. Built-in list, refreshed from the API when it can be."""
        live: dict[str, dict[str, Any]] = {}
        if self.route in ("direct", "api_market"):
            try:
                res = self._request("GET", self.base + "/api/styles", 30)
                if res.status_code == 200:
                    for s in _json(res).get("styles") or []:
                        if isinstance(s, dict) and isinstance(s.get("name"), str):
                            live[s["name"]] = s
            except TransientError:
                pass
        out = []
        names = list(STYLES) + [n for n in live if n not in STYLES]
        for name in names:
            credits, w, h, note = STYLES.get(name, (None, 0, 0, ""))
            s = live.get(name, {})
            item: dict[str, Any] = {
                "name": name,
                "width": w or s.get("width"),
                "height": h or s.get("height"),
                "note": note or s.get("description") or "",
            }
            if self.route == "api_market" and isinstance(s.get("usd_per_image"), (int, float)):
                item["usd_per_image"] = s["usd_per_image"]
            elif credits is not None and self.route == "direct":
                item["credits_per_image"] = credits
                item["usd_per_image"] = float(usd(credits)[1:])
            out.append(item)
        return out

    # ----- generation -----

    def start(self, prompt: str, style: str, count: int = 1, negative_prompt: str = "") -> str:
        """Starts a generation and returns its id. Sent once: never call again because this failed or was slow."""
        prompt = (prompt or "").strip()
        if not prompt:
            raise ClipCloudError("The prompt is empty.")
        if len(prompt) > MAX_PROMPT:
            raise ClipCloudError("The prompt is too long (%d characters, at most %d)." % (len(prompt), MAX_PROMPT))
        style = find_style(style)
        count = int(count or 1)
        if not 1 <= count <= MAX_COUNT:
            raise ClipCloudError("count must be from 1 to %d." % MAX_COUNT)
        negative_prompt = (negative_prompt or "").strip()

        if self.route == "apify":
            body: dict[str, Any] = {"prompt": prompt, "styleName": style, "count": count}
            if negative_prompt:
                body["negativePrompt"] = negative_prompt
            url = "%s/acts/%s/runs" % (APIFY_BASE, APIFY_ACTOR)
        else:
            body = {"prompt": prompt, "styleName": style, "count": count}
            if negative_prompt:
                body["negative_prompt"] = negative_prompt
            url = self.base + "/api/creation"
        try:
            res = self.http.request("POST", url, json=body, headers=self._headers(), timeout=POST_TIMEOUT)
        except requests.RequestException as e:
            # The request may have reached the server: a generation may exist and may be billed.
            raise ClipCloudError(
                "The request to start the generation broke off (%s). The generation may have started anyway, "
                "so it was not sent again. Check your balance or history before you try again." % type(e).__name__
            ) from e
        data = _json(res)
        if self.route == "apify":
            run = data.get("data") if isinstance(data.get("data"), dict) else {}
            if res.status_code not in (200, 201) or not run.get("id"):
                if res.status_code == 404:
                    raise ClipCloudError("The Apify actor %s was not found." % APIFY_ACTOR.replace("~", "/"))
                raise self._fail(res, data, "Could not start the generation")
            return str(run["id"])
        if res.status_code != 200 or not data.get("success") or not data.get("creation_id"):
            err = self._fail(res, data, "Could not start the generation")
            if isinstance(err, TransientError):
                # 5xx after the request arrived: a generation may exist. Do not let anyone retry blindly.
                raise ClipCloudError(str(err) + " The generation may have started anyway; check before you try again.")
            raise err
        return str(data["creation_id"])

    def check(self, gen_id: str, wait: int = 0, timeout: float = 60) -> Generation:
        """One check of a generation. On api.market and Apify the server may hold the request up to `wait` seconds.
        `timeout` caps the whole request, so a check never runs past the caller's time budget."""
        gen_id = (gen_id or "").strip()
        if not gen_id:
            raise ClipCloudError("The generation id is empty.")
        if self.route == "apify":
            return self._check_apify(gen_id, wait, timeout)
        url = self.base + "/api/creation/" + quote(gen_id, safe="")
        params = None
        if self.route == "api_market" and wait > 0:
            params = {"wait": min(int(wait), 110)}
            timeout = max(timeout, params["wait"] + 10)
        res = self._request("GET", url, timeout, params=params)
        if res.status_code in (429, 502, 503, 504):
            raise TransientError("ClipCloud is busy (%s)." % res.status_code)
        data = _json(res)
        if res.status_code == 200 and data.get("success") is False and data.get("status") != "in_progress":
            censored = int(data.get("censored") or 0)
            msg = _clean(data.get("message"))
            if censored:
                msg = "The content filter blocked all images. It cost nothing. Try a different prompt."
            return Generation(gen_id, "failed", censored=censored, message=msg or "The generation failed. It cost nothing.")
        if res.status_code == 200 and isinstance(data.get("results"), list):
            urls = [u for u in data["results"] if isinstance(u, str)]
            gen = Generation(gen_id, "succeeded" if urls else "failed", urls=urls, censored=int(data.get("censored") or 0))
            if self.route == "direct":
                if isinstance(data.get("cost"), (int, float)):
                    gen.cost_credits = float(data["cost"])
                if isinstance(data.get("free_cost"), (int, float)):
                    gen.free_used = int(data["free_cost"])
            elif isinstance(data.get("usd"), (int, float)):
                gen.cost_usd = float(data["usd"])
            if not urls:
                gen.message = "No image was made."
            return gen
        if res.status_code == 200:
            return Generation(gen_id, "in_progress")
        if res.status_code == 500 or (res.status_code == 404 and self.route == "direct"):
            # ClipCloud also answers 500 for a valid id now and then: not proof that the generation is gone
            raise NotFoundNow("ClipCloud could not find generation %s right now (%s)." % (gen_id, res.status_code))
        if res.status_code in (400, 404):
            raise ClipCloudError("Generation %s was not found (%s%s). Use the id exactly as returned; ids are kept for a limited time."
                                 % (gen_id, res.status_code, ", " + _clean(data.get("message")) if data.get("message") else ""))
        raise self._fail(res, data, "Could not check the generation")

    def _check_apify(self, run_id: str, wait: int, timeout: float) -> Generation:
        hold = max(0, min(int(wait), 60))
        res = self._request("GET", "%s/actor-runs/%s" % (APIFY_BASE, quote(run_id, safe="")), max(timeout, hold + 10),
                            params={"waitForFinish": hold})
        if res.status_code in (429, 500, 502, 503, 504):
            raise TransientError("Apify is busy (%s)." % res.status_code)
        body = _json(res)
        run = body.get("data") if isinstance(body.get("data"), dict) else {}
        if res.status_code == 404:
            raise ClipCloudError("Apify run %s was not found. Use the id exactly as returned." % run_id)
        if res.status_code != 200 or not run:
            raise self._fail(res, body, "Could not check the Apify run")
        status = run.get("status")
        if status in ("READY", "RUNNING", "TIMING-OUT", "ABORTING"):
            return Generation(run_id, "in_progress")
        dataset = run.get("defaultDatasetId")
        res = self._request("GET", "%s/datasets/%s/items" % (APIFY_BASE, quote(str(dataset), safe="")), max(5, min(timeout, 30)),
                            params={"clean": "true", "format": "json"})
        try:
            items = res.json() if res.status_code == 200 else None
        except ValueError:
            items = None
        if not isinstance(items, list):
            if res.status_code in (429, 500, 502, 503, 504):
                raise TransientError("Apify is busy (%s)." % res.status_code)
            raise self._fail(res, _json(res), "Could not read the Apify results")
        urls, errors, censored = [], [], 0
        for item in items:
            if not isinstance(item, dict):
                continue
            image = item.get("image") if isinstance(item.get("image"), dict) else {}
            if item.get("status") == "succeeded" and image.get("url"):
                urls.append(str(image["url"]))
            elif item.get("status") == "failed":
                err = item.get("error") if isinstance(item.get("error"), dict) else {}
                if err.get("code") == "censored":
                    censored += 1
                errors.append(_clean(err.get("message") or err.get("code") or "failed"))
        # a run that failed or timed out may still have saved (and billed) some images: return them
        gen = Generation(run_id, "succeeded" if urls else "failed", urls=urls, censored=censored)
        notes = sorted(set(errors))
        if status != "SUCCEEDED":
            note = _clean(run.get("statusMessage"))
            notes.insert(0, "The Apify run ended with status %s.%s" % (status, " " + note if note else ""))
        if notes:
            gen.message = " ".join(n if n.endswith(".") else n + "." for n in notes)
        elif not urls:
            gen.message = "The run finished without images."
        return gen

    def wait(self, gen_id: str, seconds: float = 0, deadline: Optional[float] = None) -> Generation:
        """Checks the generation until it ends or the time is up. `deadline` is a clock() value; without it the
        wait lasts `seconds` from now. Temporary errors do not end the wait. "Not found" answers end it only
        after NOT_FOUND_LIMIT in a row, with status error (the generation may still finish)."""
        if deadline is None:
            deadline = self.clock() + max(0, seconds)
        last_error: Optional[TransientError] = None
        not_found = 0
        checks = 0
        while True:
            left = deadline - self.clock()
            if self.route == "direct" and left > 0:
                # the direct API asks for a check about every 30 seconds; the first one comes a bit sooner
                self.sleep(min(15 if checks == 0 else POLL_SECONDS, left))
                left = deadline - self.clock()
            # the server holds a long poll a bit less than the time left, and each request ends in time
            cap = 110 if self.route == "api_market" else 60
            hold = 0 if self.route == "direct" else int(max(0, min(left - 10, cap)))
            timeout = max(MIN_TIMEOUT, min(60, left)) if hold == 0 else hold + 10
            checks += 1
            try:
                gen = self.check(gen_id, wait=hold, timeout=timeout)
                last_error, not_found = None, 0
            except NotFoundNow as e:
                last_error, not_found = e, not_found + 1
                gen = Generation(gen_id, "in_progress")
                if not_found >= NOT_FOUND_LIMIT:
                    return Generation(gen_id, "error", temporary=False, message=(
                        "ClipCloud did not find generation %s in %d checks. If the id is right, the generation may "
                        "still finish: run get_image with it later. If not, use the creation_id exactly as returned."
                        % (gen_id, NOT_FOUND_LIMIT)))
            except TransientError as e:
                last_error = e
                gen = Generation(gen_id, "in_progress")
            if gen.status != "in_progress":
                return gen
            left = deadline - self.clock()
            if left <= 0:
                break
            if self.route != "direct" and (last_error or hold == 0):
                self.sleep(min(10, left))  # no tight loop after an error
        gen = Generation(gen_id, "in_progress")
        if last_error:
            gen.message = str(last_error)
        return gen

    def download(self, gen: Generation, end: Optional[float] = None) -> tuple[list[Image], str]:
        """Downloads the finished images right away (links are temporary). Returns the images that downloaded
        and a note about the ones that did not; never raises for a single bad image. `end` is a clock() value:
        each request is cut to the time left, and no second try is made when little time is left."""
        images: list[Image] = []
        problems: list[str] = []
        for n, url in enumerate(gen.urls, 1):
            headers = {"User-Agent": USER_AGENT}
            if self.route == "apify" and url.startswith(APIFY_BASE):
                headers["Authorization"] = "Bearer " + self.key
            data, mime, status = b"", "", 0
            for attempt in range(2):
                left = None if end is None else end - self.clock()
                if attempt and left is not None and left < 10:
                    break
                timeout = DOWNLOAD_TIMEOUT if left is None else min(DOWNLOAD_TIMEOUT, max(5, left))
                try:
                    res = self.http.get(url, headers=headers, timeout=timeout)
                except requests.RequestException:
                    continue
                status = res.status_code
                if status == 200 and res.content:
                    data, mime = res.content, (res.headers.get("Content-Type") or "").split(";")[0].strip()
                    break
                if status == 404:
                    break
            if not data:
                problems.append("image %d %s" % (n, "link has expired" if status == 404 else "could not be downloaded"))
                continue
            if not mime.startswith("image/"):
                mime = "image/webp" if data[8:12] == b"WEBP" else "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
            ext = {"image/webp": "webp", "image/png": "png", "image/jpeg": "jpg"}.get(mime, "webp")
            images.append(Image(data, mime, "clipcloud-%s-%d.%s" % (gen.id[:8], n, ext)))
        note = ""
        if problems:
            note = "Not downloaded: %s. Run Get Image with this creation_id soon to try again." % ", ".join(problems)
        return images, note
