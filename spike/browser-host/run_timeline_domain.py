"""
Issue #30 (CR-001, CR-009): the shared timeline's visible time domain in a
real browser, with real ECharts, on a synthetic workspace only.

    .venv/bin/python spike/browser-host/run_timeline_domain.py [--chrome PATH] [--json OUT]

Needs the server-mode UI built from this checkout (`cd web && npm run build`).
Starts this checkout's server in-process on a throwaway data root, imports a
synthetic SkyView recording (lane markers, engine status words) and a
synthetic Garmin flight, adds a Research notebook with a live log view and a
watched folder holding one skipped log (for Log preview). No private data.

Each case reads the committed React state (the timeline's visibleWindow,
which drives the header, the minimap and the ECO/POWER strip) and the live
ECharts instance, and reports the pixel error of the chart's x mapping at
the header's endpoints (and at the strip's painted band edges when the mode
is on). A case passes at <= 1 CSS px. Channel responses can be held to force
the asynchronous orders that triggered CR-001 and the stale-reply race.
Exit status: 0 when every case passes.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent.parent
LIMIT_PX = 1.0

# Read-only probe: finds the TimelinePanel's `tl` prop and the ECharts
# instance in the committed React tree. Not application code.
PROBE = r"""
window.__probe = (index = 0) => {
  const panel = document.querySelectorAll("#timeline")[index];
  if (!panel) return { error: "no timeline" };
  const canvas = [...panel.querySelectorAll("canvas")].find(c => Math.abs(c.getBoundingClientRect().height - 260) < 1);
  if (!canvas) return { error: "no chart" };
  let root = panel[Object.keys(panel).find(k => k.startsWith("__reactFiber$"))];
  while (root?.return) root = root.return;
  const stack = [root?.stateNode?.current]; let fiber;
  while (stack.length) {
    const n = stack.pop(); if (!n) continue;
    if (n.stateNode instanceof Element && n.stateNode.contains(canvas) && n.stateNode !== panel && n.stateNode.querySelector("canvas") === canvas && !n.stateNode.querySelector("#timeline")) fiber = n;
    stack.push(n.sibling, n.child);
  }
  let chart, tl, view;
  for (let f = fiber; f; f = f.return) {
    if (f.memoizedProps?.tl?.visibleWindow) tl = f.memoizedProps.tl;
    if (typeof f.type !== "function") continue;
    for (let h = f.memoizedState; h; h = h.next) {
      const v = h.memoizedState;
      if (v?.current?.convertToPixel && v.current.getDom?.().contains(canvas)) chart = v.current;
      if (v?.spans && v?.changes) view = v;
    }
  }
  if (!chart || !tl) return { error: "handles missing " + !!chart + " " + !!tl };
  const [lo, hi] = tl.visibleWindow;
  const rect = chart.getDom().getBoundingClientRect(), left = 32, right = rect.width - 24;
  const px = t => chart.convertToPixel({ xAxisIndex: 0 }, t);
  const opt = chart.getOption(), dz = opt.dataZoom[0], ax = opt.xAxis[0];
  const out = {
    header: panel.querySelector(".mono")?.textContent ?? null,
    visible: [lo, hi], fullEnd: tl.fullEnd, domain: [dz.startValue, dz.endValue], axisMax: ax.max ?? null,
    seriesKey: tl.series.flight_id, loaded: Object.keys(tl.series.channels).sort(), active: tl.activeChannelIds,
    width: right - left, endpointError: Math.max(Math.abs(px(lo) - left), Math.abs(px(hi) - right)), bandError: null,
  };
  const band = panel.querySelector('[aria-label="Engine mode transitions"]');
  if (band && view) {
    const painted = [...band.querySelectorAll("div[title]")];
    const spans = view.spans.filter(s => s.inferred && s.end >= lo && s.start <= hi);
    if (painted.length === spans.length) {
      let worst = 0;
      spans.forEach((s, i) => {
        const b = painted[i].getBoundingClientRect();
        if (s.start >= lo) worst = Math.max(worst, Math.abs(b.left - rect.left - px(s.start)));
        if (s.end <= hi) worst = Math.max(worst, Math.abs(b.right - rect.left - px(s.end)));
      });
      out.bandError = worst; out.bands = spans.length;
    } else out.bandError = "span count " + painted.length + "/" + spans.length;
  }
  return out;
};
"""


def build_workspace(tmp: Path):
    """A throwaway data root with synthetic recordings. Returns (base URL, ids)."""
    os.environ["SLINGOLOGY_EIS_HOME"] = str(tmp / "home")
    (tmp / "home").mkdir()
    sys.path.insert(0, str(ROOT))
    from slingology_eis import server
    if not Path(server.__file__).resolve().is_relative_to(ROOT):
        raise RuntimeError("imported another checkout's engine")
    from tests.unit.test_engine_status import CLEAR, SET, field
    from tests.unit.test_lane_check import NAME, recording
    from tests.unit.test_research_ops import _research_log
    from tests.unit.test_server import _flying_log_bytes

    http = server.build_server(None, None, 0, True)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{http.server_port}"
    opener = build_opener(ProxyHandler({}))

    def call(op, **params):
        body = json.dumps({"op": op, "params": params, "request_id": "i30"}).encode()
        with opener.open(Request(base + "/rpc", body, {"Content-Type": "application/json"}), timeout=120) as r:
            obj = json.load(r)
        if not obj.get("ok"):
            raise RuntimeError(f"{op}: {obj.get('error')}")
        return obj["result"]

    def upload(name, data):
        res = call("import_files", files=[{"filename": name, "content_base64": base64.b64encode(data).decode()}])
        return res["results"][0]["flight_id"]

    call("create_workspace", name="Issue 30 synthetic", engine_model="912iS")
    garmin = upload("log_20260102_120000_TEST.csv", _research_log("2026-01-02"))
    rows = recording({2: "B", 8: "A"}, flight=True).decode().splitlines()
    for i in range(1, len(rows)):
        rows[i] = field(rows[i], "ENGINE STATUS (CAN)", CLEAR if i in (200, 201, 207) else SET)
    sky = upload(NAME, ("\n".join(rows) + "\n").encode())
    study = call("study_create", name="Issue 30 synthetic", question="Synthetic log view")["study_id"]
    call("study_cells_append", study_id=study, cell={
        "kind": "logview", "flight": garmin, "start_s": 108, "end_s": 192, "channels": ["rpm", "map_inhg"],
        "marks": [[150, "Synthetic centre"]], "caption": "Synthetic 108 to 192 seconds"})
    # One skipped log in a watched folder: an engine that never ran (Log preview).
    logs = tmp / "logs"
    logs.mkdir()
    (logs / "log_20260103_120000_TEST.csv").write_bytes(_flying_log_bytes("2026-01-03", rpm_override=lambda i: 0))
    call("add_log_folder", path=str(logs))
    call("scan_workspace")
    skipped = [e["filename"] for e in call("list_exclusions", include_automatic=True)["entries"]]
    return http, base, {"garmin": garmin, "sky": sky, "study": study, "skipped": skipped[0] if skipped else None}


def rpc(base: str, op: str, **params):
    opener = build_opener(ProxyHandler({}))
    body = json.dumps({"op": op, "params": params, "request_id": "i30"}).encode()
    with opener.open(Request(base + "/rpc", body, {"Content-Type": "application/json"}), timeout=60) as r:
        return json.load(r)["result"]


def forget_last_preset(base: str):
    """Choosing a preset is remembered (app settings); every case starts on Overview."""
    settings = rpc(base, "get_app_settings")
    chart = dict(settings.get("flight_chart") or {})
    chart.pop("last_preset_id", None)
    rpc(base, "save_app_settings", settings={**settings, "flight_chart": chart})


class Holds:
    """Hold get_flight_series replies (whole-flight requests only) per flight id."""

    def __init__(self):
        self.held: dict[str, list] = {}
        self.hold_ids: set[str] = set()
        self.delivered: list[str] = []      # held replies the page has received
        self.released: dict = {}

    async def handler(self, route):
        req = route.request
        try:
            body = json.loads(req.post_data or "{}")
        except ValueError:
            body = {}
        p = body.get("params") or {}
        if body.get("op") == "get_flight_series" and "start_s" not in p and p.get("flight_id") in self.hold_ids:
            gate = asyncio.Event()
            self.held.setdefault(p["flight_id"], []).append(gate)
            await gate.wait()
            self.released[req] = p["flight_id"]
        await route.continue_()

    def finished(self, req):
        if req in self.released:
            self.delivered.append(self.released.pop(req))

    async def wait_delivered(self, page, fid, n=1, timeout=30.0):
        waited = 0.0
        while self.delivered.count(fid) < n and waited < timeout:
            await page.wait_for_timeout(100)
            waited += 0.1
        if self.delivered.count(fid) < n:
            raise RuntimeError("held reply never reached the page")
        await page.wait_for_timeout(500)    # let React apply it

    def release(self, fid):
        for gate in self.held.pop(fid, []):
            gate.set()
        self.hold_ids.discard(fid)


async def run(base: str, ids: dict, chrome: str | None) -> list[dict]:
    from playwright.async_api import async_playwright
    results: list[dict] = []

    async def settle(page, index=0, timeout=20.0):
        """Two equal probes 400 ms apart with no request outstanding."""
        last, waited = None, 0.0
        while waited < timeout:
            await page.wait_for_timeout(400)
            waited += 0.4
            cur = await page.evaluate(f"window.__probe({index})")
            if "error" not in cur and cur == last:
                return cur
            last = cur
        return last or {"error": "timeout"}

    def check(case, snap, *, visible=None, key=None, extra=None):
        ok = "error" not in snap and snap["endpointError"] <= LIMIT_PX
        detail = {}
        if ok:
            # The chart's own window must be the header's, not only map onto it.
            dv = max(abs(snap["domain"][0] - snap["visible"][0]), abs(snap["domain"][1] - snap["visible"][1]))
            detail["domain_vs_header_s"] = round(dv, 3)
            scale = snap["width"] / (snap["visible"][1] - snap["visible"][0])
            ok = dv * scale <= LIMIT_PX
            if visible is not None:
                ok = ok and abs(snap["visible"][0] - visible[0]) < 0.01 and abs(snap["visible"][1] - visible[1]) < 0.01
            if key is not None:
                ok = ok and snap["seriesKey"] == key
            if isinstance(snap.get("bandError"), (int, float)):
                ok = ok and snap["bandError"] <= LIMIT_PX
            elif snap.get("bandError") is not None:
                ok = False
        if extra is not None:
            ok = ok and extra
        row = {"case": case, "pass": bool(ok), **detail, **({k: snap.get(k) for k in (
            "header", "visible", "domain", "fullEnd", "axisMax", "endpointError", "bandError", "seriesKey", "width")}
            if "error" not in snap else {"error": snap["error"]})}
        results.append(row)
        flag = "PASS" if ok else "FAIL"
        print(f"{flag} {case}: header={row.get('header')} visible={_r(row.get('visible'))} "
              f"chart={_r(row.get('domain'))} endpoint_px={_r(row.get('endpointError'))} band_px={_r(row.get('bandError'))}",
              flush=True)

    async with async_playwright() as p:
        launch = {"headless": True, "args": ["--no-sandbox", "--no-proxy-server"]}
        launch.update({"executable_path": chrome} if chrome else {"channel": "chrome"})
        browser = await p.chromium.launch(**launch)

        async def fresh(width=1400, hold: Holds | None = None):
            forget_last_preset(base)
            page = await browser.new_page(viewport={"width": width, "height": 1000})
            await page.add_init_script(PROBE)
            if hold:
                await page.route("**/rpc", hold.handler)
                page.on("requestfinished", hold.finished)
            await page.goto(base + "/")
            await page.get_by_text("2026-").first.wait_for(timeout=60000)
            return page

        async def open_flight(page, fid):
            await page.evaluate(f"location.hash = '#/flights/{fid}'")
            await page.locator("#timeline canvas").first.wait_for(timeout=60000)

        async def preset(page, name):
            await page.get_by_role("button", name=name, exact=True).first.click()

        async def plot_center(page):
            return await page.evaluate("""() => { const c = [...document.querySelectorAll('#timeline canvas')]
              .find(c => Math.abs(c.getBoundingClientRect().height - 260) < 1).getBoundingClientRect();
              return [c.left + c.width / 2, c.top + 130]; }""")

        async def drag(page, dx):
            x, y = await plot_center(page)
            await page.mouse.move(x, y)
            await page.mouse.down()
            await page.mouse.move(x + dx, y, steps=8)
            await page.mouse.up()

        async def wheel(page, ticks=4):
            x, y = await plot_center(page)
            await page.mouse.move(x, y)
            for _ in range(ticks):
                await page.mouse.wheel(0, -240)
                await page.wait_for_timeout(120)

        sky, garmin = ids["sky"], ids["garmin"]
        for width in (1400, 760):
            w = f" @{width}px"
            page = await fresh(width)
            await open_flight(page, sky)
            check("SkyView initial load, no navigation" + w, await settle(page), key=sky)
            await page.close()

            hold = Holds()
            page = await fresh(width, hold)
            await open_flight(page, sky)
            s0 = await settle(page)
            hold.hold_ids.add(sky)
            await preset(page, "Fuel system")
            await page.wait_for_timeout(1500)
            interim = await page.evaluate("window.__probe(0)")
            hold.release(sky)
            check("uncached preset, reply held 1.5 s (the 8 s failure)" + w, await settle(page), visible=s0.get("visible"), key=sky)
            results[-1]["interim_domain"] = interim.get("domain")
            await preset(page, "Overview")
            check("cached preset change" + w, await settle(page), visible=s0.get("visible"), key=sky)
            await page.close()

        # Recording switches, without and with prior navigation, held replies.
        hold = Holds()
        page = await fresh(1400, hold)
        await open_flight(page, garmin)
        check("Garmin initial load", await settle(page), key=garmin)
        hold.hold_ids.add(sky)
        await open_flight(page, sky)
        await page.wait_for_timeout(1500)
        hold.release(sky)
        check("Garmin -> SkyView, reply held", await settle(page), key=sky)
        await page.get_by_role("button", name="+").first.click()
        nav = await settle(page)
        check("SkyView + zoom", nav, key=sky)
        await open_flight(page, garmin)
        check("SkyView (zoomed) -> Garmin", await settle(page), key=garmin)
        await wheel(page)
        await page.wait_for_timeout(600)
        check("Garmin wheel zoom before navigation", await settle(page), key=garmin)
        await open_flight(page, sky)
        check("Garmin (wheel-zoomed) -> SkyView", await settle(page), key=sky)
        await page.close()

        # A user's own viewport survives a preset whose reply is late.
        hold = Holds()
        page = await fresh(1400, hold)
        await open_flight(page, sky)
        await settle(page)
        await wheel(page)
        await drag(page, 60)
        kept = await settle(page)
        check("wheel zoom + drag before navigation", kept, key=sky)
        hold.hold_ids.add(sky)
        await preset(page, "Thermal")
        await page.wait_for_timeout(1500)
        hold.release(sky)
        check("…then uncached preset, reply held: window kept", await settle(page), visible=kept.get("visible"), key=sky)
        await page.get_by_role("button", name="+").first.click()
        await settle(page)
        await drag(page, -50)
        kept = await settle(page)
        check("navigation then drag", kept, key=sky)
        hold.hold_ids.add(sky)
        await preset(page, "Electrical")
        await page.wait_for_timeout(1500)
        hold.release(sky)
        check("…then uncached preset, reply held: window kept", await settle(page), visible=kept.get("visible"), key=sky)
        await page.get_by_text("Full flight").first.click()
        check("Full flight", await settle(page), key=sky)
        # Detail: zoom under 600 s, pan, let the detail replace the overview.
        for _ in range(2):
            await page.get_by_role("button", name="+").first.click()
            await settle(page)
        await drag(page, 120)
        check("detail window after zoom and drag", await settle(page), key=sky)
        await page.set_viewport_size({"width": 1100, "height": 1000})
        check("after resize to 1100 px", await settle(page), key=sky)
        await page.close()

        # ECO/POWER strip, on: band edges vs chart, after a held preset.
        hold = Holds()
        page = await fresh(1400, hold)
        await open_flight(page, sky)
        await settle(page)
        await page.get_by_label("ECO/POWER mode").check()
        await page.wait_for_timeout(1500)
        check("ECO/POWER on, full flight", await settle(page), key=sky)
        hold.hold_ids.add(sky)
        await preset(page, "Fuel system")
        await page.wait_for_timeout(1500)
        hold.release(sky)
        check("ECO/POWER on, uncached preset held", await settle(page), key=sky)
        btn = page.locator('[aria-label="Engine mode transitions"] button').first
        if await btn.count():
            await btn.click()
            check("ECO/POWER transition selected (21 s window)", await settle(page), key=sky)
        await page.close()

        # Stale replies: A's late reply must not land in B's chart (A -> B) or a reopened A (A -> B -> A).
        hold = Holds()
        page = await fresh(1400, hold)
        await open_flight(page, sky)
        await settle(page)
        hold.hold_ids.add(sky)
        await preset(page, "Fuel system")
        await page.wait_for_timeout(300)
        await open_flight(page, garmin)
        before = await settle(page)
        hold.release(sky)
        await hold.wait_delivered(page, sky)
        after = await settle(page)
        check("stale A reply after switch to B", after, key=garmin,
              extra=after.get("seriesKey") == garmin and after.get("loaded") == before.get("loaded"))
        results[-1]["loaded_before"], results[-1]["loaded_after"] = before.get("loaded"), after.get("loaded")
        await page.close()

        page = await fresh(1400, hold := Holds())
        await open_flight(page, sky)
        await settle(page)
        hold.hold_ids.add(sky)
        await preset(page, "Thermal")
        await page.wait_for_timeout(300)
        await open_flight(page, garmin)
        await settle(page)
        held = hold.held.pop(sky, [])
        hold.hold_ids.discard(sky)
        await open_flight(page, sky)
        reopened = await settle(page)
        for gate in held:
            gate.set()
        await hold.wait_delivered(page, sky)
        after = await settle(page)
        check("stale A reply after A -> B -> A", after, key=sky, extra=after.get("loaded") == reopened.get("loaded"))
        results[-1]["loaded_reopened"], results[-1]["loaded_after"] = reopened.get("loaded"), after.get("loaded")
        await page.close()

        # Shared consumers: Research live log view and Log preview.
        page = await fresh(1400)
        await page.evaluate(f"location.hash = '#/research/{ids['study']}'")
        await page.locator('[data-testid="logview-live"] canvas').first.wait_for(timeout=60000)
        check("Research live log view (108–192 s)", await settle(page), visible=[108, 192])
        await drag(page, 60)
        check("Research live log view after drag", await settle(page))
        await page.close()
        if ids.get("skipped"):
            page = await fresh(1400)
            await page.evaluate("location.hash = '#/logs/' + encodeURIComponent(%s)" % json.dumps(ids["skipped"]))
            await page.locator("#timeline canvas").first.wait_for(timeout=60000)
            check("Log preview initial", await settle(page))
            await preset(page, "Thermal")
            check("Log preview preset change", await settle(page))
            await page.close()
        else:
            results.append({"case": "Log preview", "pass": False, "error": "no skipped log in the synthetic set"})
        await browser.close()
    return results


def _r(v):
    if isinstance(v, list):
        return [round(x, 2) if isinstance(x, float) else x for x in v]
    return round(v, 3) if isinstance(v, float) else v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", help="Chrome executable (default: Playwright's 'chrome' channel)")
    ap.add_argument("--json", help="write the results here")
    args = ap.parse_args()
    if not (ROOT / "web" / "dist" / "index.html").exists():
        print("Build the UI first: cd web && npm run build", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="eis-i30-") as folder:
        http, base, ids = build_workspace(Path(folder))
        try:
            results = asyncio.run(run(base, ids, args.chrome))
        finally:
            http.shutdown()
            http.server_close()
    failed = [r["case"] for r in results if not r["pass"]]
    print(f"{len(results) - len(failed)}/{len(results)} cases pass" + (f"; failed: {failed}" if failed else ""))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
