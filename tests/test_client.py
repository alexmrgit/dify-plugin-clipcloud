"""Offline tests of clipcloud_client with a fake HTTP session. Run: python3 -m pytest tests -q"""
import os
import sys
import unittest

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import clipcloud_client as cc  # noqa: E402


class Res:
    def __init__(self, status, body=None, content=b"", ctype="application/json"):
        self.status_code = status
        self._body = body
        self.content = content
        self.headers = {"Content-Type": ctype}

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeHTTP:
    """Answers from a list of (method, url fragment, response or exception)."""

    def __init__(self, script, clock=None):
        self.script = list(script)
        self.calls = []
        self.clock = clock

    def request(self, method, url, headers=None, timeout=None, **kw):
        self.calls.append((method, url, headers, dict(kw, timeout=timeout)))
        held = (kw.get("params") or {}).get("wait") or (kw.get("params") or {}).get("waitForFinish") or 0
        for i, (m, frag, res) in enumerate(self.script):
            if m == method and frag in url:
                del self.script[i]
                if isinstance(res, Exception):
                    raise res
                if self.clock and isinstance(res._body, dict) and "in_progress" in str(res._body) or "RUNNING" in str(res._body):
                    self.clock.t += held  # the server held the request
                return res
        raise AssertionError("unexpected %s %s" % (method, url))

    def get(self, url, headers=None, timeout=None):
        return self.request("GET", url, headers=headers, timeout=timeout)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "


def client(route, script, key="clip-test"):
    clock = Clock()
    http = FakeHTTP(script, clock)
    return cc.ClipCloud(route, key, session=http, sleep=clock.sleep, clock=clock), http, clock


class DirectRoute(unittest.TestCase):
    def test_generate_and_download(self):
        c, http, clock = client("direct", [
            ("POST", "/api/creation", Res(200, {"success": True, "creation_id": "abcd1234-0000"})),
            ("GET", "/api/creation/abcd1234-0000", Res(200, {"success": True, "status": "in_progress"})),
            ("GET", "/api/creation/abcd1234-0000", Res(200, {"success": True, "results": ["https://img/1.webp"], "cost": 1.9, "censored": 0})),
            ("GET", "https://img/1.webp", Res(200, None, WEBP, "image/webp")),
        ])
        gid = c.start("a cat", "hd-hq", 1, "text")
        self.assertEqual(gid, "abcd1234-0000")
        body = http.calls[0][3]["json"]
        self.assertEqual(body["styleName"], "HD-HQ")
        self.assertEqual(body["negative_prompt"], "text")
        self.assertEqual(http.calls[0][2]["Authorization"], "Bearer clip-test")
        gen = c.wait(gid, 100)
        self.assertEqual(gen.status, "succeeded")
        self.assertEqual(gen.cost_credits, 1.9)
        imgs, note = c.download(gen)
        self.assertEqual(note, "")
        self.assertEqual(imgs[0].mime_type, "image/webp")
        self.assertEqual(imgs[0].filename, "clipcloud-abcd1234-1.webp")
        self.assertEqual(clock.t, 45)  # 15 s, then 30 s

    def test_wait_runs_out(self):
        c, http, clock = client("direct", [("GET", "/api/creation/x", Res(200, {"success": True, "status": "in_progress"}))] * 5)
        gen = c.wait("x", 100)
        self.assertEqual(gen.status, "in_progress")
        self.assertEqual(clock.t, 100)
        self.assertEqual(len(http.calls), 4)  # at 15, 45, 75 and 100 s

    def test_transient_errors_do_not_stop(self):
        c, _, _ = client("direct", [
            ("GET", "/api/creation/x", requests.ConnectionError()),
            ("GET", "/api/creation/x", Res(503, {})),
            ("GET", "/api/creation/x", Res(200, {"success": True, "results": ["u"], "free_cost": 1})),
        ])
        gen = c.wait("x", 200)
        self.assertEqual(gen.status, "succeeded")
        self.assertEqual(gen.free_used, 1)

    def test_all_censored(self):
        c, _, _ = client("direct", [("GET", "/api/creation/x", Res(200, {"success": False, "censored": 2, "message": "Error! All images was censored."}))])
        gen = c.check("x")
        self.assertEqual(gen.status, "failed")
        self.assertEqual(gen.censored, 2)
        self.assertIn("cost nothing", gen.message)

    def test_post_network_error_is_not_retried(self):
        c, http, _ = client("direct", [("POST", "/api/creation", requests.ConnectionError())])
        with self.assertRaises(cc.ClipCloudError) as e:
            c.start("a cat", "HD-HQ")
        self.assertIn("may have started", str(e.exception))
        self.assertEqual(len(http.calls), 1)

    def test_post_500_is_not_transient(self):
        c, _, _ = client("direct", [("POST", "/api/creation", Res(502, {}))])
        with self.assertRaises(cc.ClipCloudError) as e:
            c.start("a cat", "HD-HQ")
        self.assertNotIsInstance(e.exception, cc.TransientError)

    def test_not_enough_balance(self):
        c, _, _ = client("direct", [("POST", "/api/creation", Res(400, {"success": False, "message": "Not enough free generations left"}))])
        with self.assertRaises(cc.ClipCloudError) as e:
            c.start("a cat", "HD-HQ")
        self.assertIn("Top up", str(e.exception))

    def test_bad_key(self):
        c, _, _ = client("direct", [("GET", "/api/users/mybalance", Res(401, {"message": "Invalid API Key"}))])
        with self.assertRaises(cc.ClipCloudError) as e:
            c.check_key()
        self.assertIn("clip-", str(e.exception))

    def test_single_500_is_temporary(self):
        c, _, _ = client("direct", [
            ("GET", "/api/creation/x", Res(500, {"message": "Object reference not set"})),
            ("GET", "/api/creation/x", Res(200, {"success": True, "results": ["u"], "cost": 0.2})),
        ])
        self.assertEqual(c.wait("x", 100).status, "succeeded")

    def test_three_500_in_a_row_end_with_error(self):
        c, http, _ = client("direct", [("GET", "/api/creation/x", Res(500, {}))] * 3)
        gen = c.wait("x", 200)
        self.assertEqual(gen.status, "error")
        self.assertIn("did not find generation", gen.message)
        self.assertEqual(len(http.calls), 3)

    def test_malformed_id_is_hard_error(self):
        c, _, _ = client("direct", [("GET", "/api/creation/x", Res(400, {"message": "bad id"}))])
        with self.assertRaises(cc.ClipCloudError) as e:
            c.check("x")
        self.assertNotIsInstance(e.exception, cc.TransientError)

    def test_partial_download(self):
        c, _, _ = client("direct", [
            ("GET", "https://img/1.webp", Res(200, None, WEBP, "image/webp")),
            ("GET", "https://img/2.webp", Res(404, {})),
        ])
        imgs, note = c.download(cc.Generation("abcd1234", "succeeded", urls=["https://img/1.webp", "https://img/2.webp"]))
        self.assertEqual(len(imgs), 1)
        self.assertIn("image 2 link has expired", note)

    def test_request_timeouts_fit_the_budget(self):
        c, http, _ = client("direct", [("GET", "/api/creation/x", Res(200, {"success": True, "status": "in_progress"}))] * 5)
        c.wait("x", 50)
        timeouts = [call[3]["timeout"] for call in http.calls]
        self.assertTrue(all(10 <= t <= 60 for t in timeouts), timeouts)
        self.assertLessEqual(timeouts[-1], 10)  # the last check comes near the deadline

    def test_validation(self):
        c, http, _ = client("direct", [])
        for args in (("", "HD-HQ"), ("x", "nope"), ("x", "HD-HQ", 11)):
            with self.assertRaises(cc.ClipCloudError):
                c.start(*args)
        self.assertEqual(http.calls, [])

    def test_no_soft_id(self):
        c, http, _ = client("direct", [("POST", "/api/creation", Res(200, {"success": True, "creation_id": "a"}))])
        c.start("a cat", "HD-HQ")
        self.assertNotIn("soft_id", http.calls[0][3]["json"])

    def test_balance(self):
        c, _, _ = client("direct", [("GET", "/api/users/mybalance", Res(200, {"balance": 400, "free_balance": 25}))])
        b = c.balance()
        self.assertEqual(b["balance_usd"], 1.0)
        self.assertIn("400 credits ($1.00)", b["text"])

    def test_mirror_base(self):
        c = cc.ClipCloud("direct", "clip-x", base_url="https://clipcloud-rumirror.clipai.pro/")
        self.assertEqual(c.base, "https://clipcloud-rumirror.clipai.pro")

    def test_other_base_url_refused(self):
        for url in ("http://clipcloud.clipai.pro", "https://example.com", "clipcloud.clipai.pro"):
            with self.assertRaises(cc.ClipCloudError):
                cc.ClipCloud("direct", "clip-x", base_url=url)


class ApiMarketRoute(unittest.TestCase):
    def test_long_poll(self):
        c, http, clock = client("api_market", [
            ("POST", "/api/creation", Res(200, {"success": True, "creation_id": "id1", "units": 8, "usd": 0.008})),
            ("GET", "/api/creation/id1", Res(200, {"success": True, "status": "in_progress"})),
            ("GET", "/api/creation/id1", Res(200, {"success": True, "status": "succeeded", "results": ["u"], "usd": 0.008})),
        ], key="mk")
        c.start("a cat", "HD-HQ")
        self.assertEqual(http.calls[0][2]["x-api-market-key"], "mk")
        self.assertTrue(http.calls[0][1].startswith(cc.API_MARKET_BASE))
        gen = c.wait("id1", 150)
        self.assertEqual(gen.status, "succeeded")
        self.assertEqual(gen.cost_usd, 0.008)
        self.assertEqual(http.calls[1][3]["params"], {"wait": 110})
        self.assertEqual(http.calls[2][3]["params"], {"wait": 30})

    def test_failed_status(self):
        c, _, _ = client("api_market", [("GET", "/api/creation/id1", Res(200, {"success": False, "status": "failed", "censored": 1, "results": []}))], key="mk")
        gen = c.check("id1")
        self.assertEqual(gen.status, "failed")

    def test_bad_key_400(self):
        c, _, _ = client("api_market", [("GET", "/api/styles", Res(400, {"message": "Missing x-api-market-key header"}))], key="mk")
        with self.assertRaises(cc.ClipCloudError) as e:
            c.check_key()
        self.assertIn("api.market", str(e.exception))


class ApifyRoute(unittest.TestCase):
    def test_run(self):
        c, http, _ = client("apify", [
            ("POST", "/acts/cliplabs~clipcloud-image-generator/runs", Res(201, {"data": {"id": "run1", "defaultDatasetId": "ds1"}})),
            ("GET", "/actor-runs/run1", Res(200, {"data": {"id": "run1", "status": "RUNNING"}})),
            ("GET", "/actor-runs/run1", Res(200, {"data": {"id": "run1", "status": "SUCCEEDED", "defaultDatasetId": "ds1"}})),
            ("GET", "/datasets/ds1/items", Res(200, [
                {"status": "succeeded", "image": {"url": "https://api.apify.com/v2/key-value-stores/s/records/a.webp"}},
                {"status": "failed", "error": {"code": "censored", "message": "The content filter blocked this image."}},
            ])),
            ("GET", "/key-value-stores/s/records/a.webp", Res(200, None, WEBP, "image/webp")),
        ], key="apify_api_x")
        rid = c.start("a cat", "anime", 2, "text")
        self.assertEqual(rid, "run1")
        self.assertEqual(http.calls[0][3]["json"], {"prompt": "a cat", "styleName": "anime", "count": 2, "negativePrompt": "text"})
        gen = c.wait(rid, 300)
        self.assertEqual(gen.status, "succeeded")
        self.assertEqual(gen.censored, 1)
        imgs, _ = c.download(gen)
        self.assertEqual(http.calls[-1][2]["Authorization"], "Bearer apify_api_x")
        self.assertEqual(len(imgs), 1)

    def test_failed_run_without_images(self):
        c, _, _ = client("apify", [
            ("GET", "/actor-runs/r", Res(200, {"data": {"status": "FAILED", "defaultDatasetId": "d"}})),
            ("GET", "/datasets/d/items", Res(200, [])),
        ], key="t")
        gen = c.check("r")
        self.assertEqual(gen.status, "failed")
        self.assertIn("FAILED", gen.message)

    def test_timed_out_run_keeps_saved_images(self):
        c, _, _ = client("apify", [
            ("GET", "/actor-runs/r", Res(200, {"data": {"status": "TIMED-OUT", "defaultDatasetId": "d", "statusMessage": "Made 1 of 2"}})),
            ("GET", "/datasets/d/items", Res(200, [{"status": "succeeded", "image": {"url": "https://api.apify.com/v2/key-value-stores/s/records/a.webp"}}])),
        ], key="t")
        gen = c.check("r")
        self.assertEqual(gen.status, "succeeded")
        self.assertIn("TIMED-OUT", gen.message)

    def test_actor_missing(self):
        c, _, _ = client("apify", [("POST", "/runs", Res(404, {"error": {"type": "record-not-found"}}))], key="t")
        with self.assertRaises(cc.ClipCloudError) as e:
            c.start("a cat", "HD-HQ")
        self.assertIn("not found", str(e.exception))




class FakeTool:
    def __init__(self):
        self.out = []

    def create_text_message(self, text):
        self.out.append(("text", text))

    def create_json_message(self, data):
        self.out.append(("json", data))

    def create_blob_message(self, blob, meta=None):
        self.out.append(("blob", meta))

    def create_variable_message(self, name, value):
        self.out.append(("var", name, value))


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import common  # noqa: E402


class FinishNeverLosesTheId(unittest.TestCase):
    def run_finish(self, c, clock, seconds=100):
        tool = FakeTool()
        for _ in common.finish(tool, c, "abcd1234-0000", clock() + seconds, clock() + seconds + 45):
            pass
        return {x[1]: x[2] for x in tool.out if x[0] == "var"}, tool

    def test_unexpected_error_returns_error_status(self):
        c, _, clock = client("direct", [("GET", "/api/creation/abcd1234-0000", Res(401, {"message": "Invalid API Key"}))])
        out, _ = self.run_finish(c, clock)
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["creation_id"], "abcd1234-0000")
        self.assertIn("Check the creation_id", out["message"])

    def test_download_failure_returns_error_status(self):
        c, _, clock = client("direct", [
            ("GET", "/api/creation/abcd1234-0000", Res(200, {"success": True, "results": ["https://img/1.webp"]})),
            ("GET", "https://img/1.webp", Res(404, {})),
        ])
        out, _ = self.run_finish(c, clock)
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["creation_id"], "abcd1234-0000")

    def test_success_emits_files(self):
        c, _, clock = client("direct", [
            ("GET", "/api/creation/abcd1234-0000", Res(200, {"success": True, "results": ["https://img/1.webp"], "cost": 1.9})),
            ("GET", "https://img/1.webp", Res(200, None, WEBP, "image/webp")),
        ])
        out, tool = self.run_finish(c, clock)
        self.assertEqual(out["status"], "succeeded")
        self.assertEqual([x for x in tool.out if x[0] == "blob"][0][1]["mime_type"], "image/webp")
        self.assertIn("1 image ready (WEBP)", [x for x in tool.out if x[0] == "text"][0][1])

    def test_bad_key_after_start_has_no_may_still_finish(self):
        c, _, clock = client("direct", [("GET", "/api/creation/abcd1234-0000", Res(401, {"message": "Invalid API Key"}))])
        out, _ = self.run_finish(c, clock)
        self.assertEqual(out["status"], "error")
        self.assertNotIn("may still finish", out["message"])

    def test_unknown_id_says_both_cases_once(self):
        c, _, clock = client("direct", [("GET", "/api/creation/abcd1234-0000", Res(500, {}))] * 3)
        out, _ = self.run_finish(c, clock, seconds=200)
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["message"].count("may still finish"), 1)
        self.assertIn("exactly as returned", out["message"])

    def test_temporary_cause_keeps_help(self):
        c, _, clock = client("direct", [("GET", "/api/creation/abcd1234-0000", Res(503, {}))] * 5)
        out, _ = self.run_finish(c, clock, seconds=40)
        self.assertEqual(out["status"], "in_progress")
        self.assertIn("get_image", out["message"])

    def test_download_respects_call_end(self):
        c, http, clock = client("direct", [("GET", "https://img/1.webp", requests.Timeout())] * 2)
        clock.t = 100
        imgs, note = c.download(cc.Generation("abcd1234", "succeeded", urls=["https://img/1.webp"]), end=105)
        self.assertEqual(imgs, [])
        self.assertEqual(len(http.calls), 1)  # no second try with 5 s left
        self.assertLessEqual(http.calls[0][3]["timeout"], 5)

    def test_apify_dataset_read_is_short(self):
        c, http, _ = client("apify", [
            ("GET", "/actor-runs/r", Res(200, {"data": {"status": "SUCCEEDED", "defaultDatasetId": "d"}})),
            ("GET", "/datasets/d/items", Res(200, [])),
        ], key="t")
        c.check("r", wait=0, timeout=60)
        self.assertLessEqual(http.calls[1][3]["timeout"], 30)

    def test_count_must_be_a_number(self):
        with self.assertRaises(cc.ClipCloudError):
            common.int_param({"count": "two"}, "count", 1, 1, 10)
        self.assertEqual(common.int_param({"count": "3"}, "count", 1, 1, 10), 3)
        self.assertEqual(common.wait_seconds({"wait_seconds": 999}), 240)


if __name__ == "__main__":
    unittest.main()
