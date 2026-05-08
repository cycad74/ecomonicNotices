"""
Admin web app for managing scrape_*.py schedulers.
Run: python admin.py   then open http://localhost:5000
"""

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, jsonify, render_template, request

_NAME_RE = re.compile(r'^scrape_[a-zA-Z0-9_]+$')

BASE_DIR = Path(__file__).parent
SCHEDULES_FILE = BASE_DIR / "schedules.json"
RUN_LOG_FILE = BASE_DIR / "run_log.json"
MAX_LOG_ENTRIES = 200

app = Flask(__name__)
scheduler = BackgroundScheduler(timezone="Asia/Seoul")

# pid → {name, process, started_at}
_running: dict[str, dict] = {}


# ── persistence helpers ──────────────────────────────────────────────────────

def _load_schedules() -> dict:
    if SCHEDULES_FILE.exists():
        return json.loads(SCHEDULES_FILE.read_text(encoding="utf-8"))
    return {}


def _save_schedules(data: dict):
    SCHEDULES_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _load_log() -> list:
    if RUN_LOG_FILE.exists():
        return json.loads(RUN_LOG_FILE.read_text(encoding="utf-8"))
    return []


def _append_log(entry: dict):
    log = _load_log()
    log.insert(0, entry)
    RUN_LOG_FILE.write_text(
        json.dumps(log[:MAX_LOG_ENTRIES], indent=2), encoding="utf-8"
    )


# ── scraper discovery ────────────────────────────────────────────────────────

def _discover_scrapers() -> list[str]:
    return sorted(p.stem for p in BASE_DIR.glob("scrape_*.py"))


# ── process management ───────────────────────────────────────────────────────

def _launch(name: str) -> dict:
    script = BASE_DIR / f"{name}.py"
    proc = subprocess.Popen(
        [sys.executable, str(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=str(BASE_DIR),
        text=True,
    )
    entry = {"name": name, "process": proc, "started_at": datetime.now().isoformat()}
    _running[name] = entry
    _append_log({"name": name, "event": "started", "ts": entry["started_at"], "pid": proc.pid})
    return entry


def _reap_finished():
    """Remove processes that have completed on their own."""
    for name in list(_running.keys()):
        proc = _running[name]["process"]
        if proc.poll() is not None:
            rc = proc.returncode
            _append_log({
                "name": name,
                "event": "finished",
                "ts": datetime.now().isoformat(),
                "returncode": rc,
            })
            del _running[name]


def _scraper_status(name: str) -> dict:
    _reap_finished()
    if name in _running:
        proc = _running[name]["process"]
        return {"state": "running", "pid": proc.pid, "started_at": _running[name]["started_at"]}
    return {"state": "idle"}


# ── scheduler helpers ────────────────────────────────────────────────────────

def _job_id(name: str) -> str:
    return f"job_{name}"


def _register_job(name: str, schedule: dict):
    """Add or replace an APScheduler cron job from a schedule dict."""
    jid = _job_id(name)
    if scheduler.get_job(jid):
        scheduler.remove_job(jid)
    if not schedule.get("enabled", True):
        return
    trigger = CronTrigger(
        day_of_week=schedule.get("day_of_week", "mon-fri"),
        hour=schedule.get("hour", 8),
        minute=schedule.get("minute", 0),
        timezone="Asia/Seoul",
    )
    scheduler.add_job(_run_scheduled, trigger, id=jid, args=[name], replace_existing=True)


def _run_scheduled(name: str):
    _reap_finished()
    if name not in _running:
        _launch(name)


def _next_run(name: str):
    job = scheduler.get_job(_job_id(name))
    if job and job.next_run_time:
        return job.next_run_time.isoformat()
    return None


# ── API routes ───────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("admin.html")


@app.route("/api/scrapers")
def api_scrapers():
    _reap_finished()
    schedules = _load_schedules()
    scrapers = []
    for name in _discover_scrapers():
        status = _scraper_status(name)
        sched = schedules.get(name, {})
        scrapers.append({
            "name": name,
            "status": status,
            "schedule": sched,
            "next_run": _next_run(name),
        })
    return jsonify(scrapers)


@app.route("/api/scrapers/<name>/run", methods=["POST"])
def api_run(name: str):
    if name not in _discover_scrapers():
        return jsonify({"error": "unknown scraper"}), 404
    _reap_finished()
    if name in _running:
        return jsonify({"error": "already running"}), 409
    _launch(name)
    return jsonify({"ok": True, "pid": _running[name]["process"].pid})


@app.route("/api/scrapers/<name>/stop", methods=["POST"])
def api_stop(name: str):
    _reap_finished()
    if name not in _running:
        return jsonify({"error": "not running"}), 404
    proc = _running[name]["process"]
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        proc.kill()
    _append_log({"name": name, "event": "stopped", "ts": datetime.now().isoformat()})
    del _running[name]
    return jsonify({"ok": True})


@app.route("/api/schedules/<name>", methods=["PUT"])
def api_upsert_schedule(name: str):
    if name not in _discover_scrapers():
        return jsonify({"error": "unknown scraper"}), 404
    body = request.get_json(force=True)
    schedules = _load_schedules()
    schedules[name] = {
        "enabled": bool(body.get("enabled", True)),
        "day_of_week": body.get("day_of_week", "mon-fri"),
        "hour": int(body.get("hour", 8)),
        "minute": int(body.get("minute", 0)),
    }
    _save_schedules(schedules)
    _register_job(name, schedules[name])
    return jsonify({"ok": True, "next_run": _next_run(name)})


@app.route("/api/schedules/<name>", methods=["DELETE"])
def api_delete_schedule(name: str):
    schedules = _load_schedules()
    schedules.pop(name, None)
    _save_schedules(schedules)
    jid = _job_id(name)
    if scheduler.get_job(jid):
        scheduler.remove_job(jid)
    return jsonify({"ok": True})


@app.route("/api/log")
def api_log():
    return jsonify(_load_log())


# ── scraper source CRUD ──────────────────────────────────────────────────────

_SCRAPER_TEMPLATE = '''\
import asyncio
import base64
import os
from datetime import datetime

from playwright.async_api import async_playwright

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")
os.makedirs(OUTPUT_DIR, exist_ok=True)


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()

        url = "https://example.com"
        await page.goto(url, wait_until="networkidle", timeout=30_000)
        await page.wait_for_timeout(4000)

        element = await page.wait_for_selector("body", timeout=15_000)
        screenshot = await element.screenshot()

        encoded = base64.b64encode(screenshot).decode()
        date_str = datetime.now().strftime("%Y%m%d")
        out_path = os.path.join(OUTPUT_DIR, f"scrape_{date_str}.html")

        html = f"""<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"><title>Scrape</title>
<style>body{{background:#111;margin:0;padding:20px;color:#eee;font-family:sans-serif}}</style>
</head>
<body>
<img src="data:image/png;base64,{encoded}" style="max-width:100%;border-radius:8px">
</body>
</html>"""
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Saved: {out_path}")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
'''


@app.route("/api/template")
def api_template():
    return jsonify({"source": _SCRAPER_TEMPLATE})


@app.route("/api/scrapers/<name>/source", methods=["GET"])
def api_get_source(name: str):
    if name not in _discover_scrapers():
        return jsonify({"error": "unknown scraper"}), 404
    source = (BASE_DIR / f"{name}.py").read_text(encoding="utf-8")
    return jsonify({"name": name, "source": source})


@app.route("/api/scrapers/<name>/source", methods=["PUT"])
def api_put_source(name: str):
    if name not in _discover_scrapers():
        return jsonify({"error": "unknown scraper"}), 404
    if name in _running:
        return jsonify({"error": "scraper is currently running — stop it first"}), 409
    body = request.get_json(force=True)
    source = body.get("source", "")
    (BASE_DIR / f"{name}.py").write_text(source, encoding="utf-8")
    return jsonify({"ok": True})


@app.route("/api/scrapers", methods=["POST"])
def api_create_scraper():
    body = request.get_json(force=True)
    name = (body.get("name") or "").strip()
    if not _NAME_RE.match(name):
        return jsonify({"error": "Name must match scrape_[a-zA-Z0-9_]+"}), 400
    path = BASE_DIR / f"{name}.py"
    if path.exists():
        return jsonify({"error": "file already exists"}), 409
    source = body.get("source") or _SCRAPER_TEMPLATE
    path.write_text(source, encoding="utf-8")
    return jsonify({"ok": True, "name": name}), 201


@app.route("/api/scrapers/<name>", methods=["DELETE"])
def api_delete_scraper(name: str):
    if name not in _discover_scrapers():
        return jsonify({"error": "unknown scraper"}), 404
    if name in _running:
        return jsonify({"error": "scraper is currently running — stop it first"}), 409
    # remove schedule
    schedules = _load_schedules()
    schedules.pop(name, None)
    _save_schedules(schedules)
    jid = _job_id(name)
    if scheduler.get_job(jid):
        scheduler.remove_job(jid)
    (BASE_DIR / f"{name}.py").unlink()
    return jsonify({"ok": True})


# ── startup ──────────────────────────────────────────────────────────────────

def _boot_scheduler():
    schedules = _load_schedules()
    for name, sched in schedules.items():
        _register_job(name, sched)
    scheduler.start()


if __name__ == "__main__":
    _boot_scheduler()
    app.run(host="0.0.0.0", port=5000, debug=False)