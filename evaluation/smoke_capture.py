"""Render the current synthetic AppTest view in isolated local Chrome before reset."""
import base64
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import urllib.request

import websocket


#Only synthetic view data crosses the process boundary. No journal or provider access.
VIEW = """
import os, json, sys
sys.path.insert(0,os.getcwd())
import streamlit as st
from app.agent import TurnMetrics
from app.kitchen import Kitchen
from app.tools import RecipeDetailsResult
from app.ui import render
st.set_page_config(layout="wide")
view=json.loads(os.environ["SMOKE_VIEW"])
k=Kitchen()
k.messages=view["messages"]
if view["detail"]:
    k.detail=RecipeDetailsResult.model_validate(view["detail"])
    k.cards=[(k.detail,None)]
for event in view["events"]:
    if "metrics" in event:
        event["metrics"]=TurnMetrics.model_validate(event["metrics"])
    k.events.append(event)
st.session_state.kitchen=k
st.session_state.workspace=view["workspace"]
st.session_state.use_gemini=view["enabled"]
st.caption("OFFLINE REHEARSAL  /  Synthetic session  /  Mock Gemini transport")
render()
"""


def wait_for(fn):
    for _ in range(80):
        try:
            result = fn()
            if result:
                return result
        except (OSError, StopIteration, IndexError, ValueError):
            pass
        time.sleep(.25)
    raise TimeoutError("Local screenshot unavailable")


def capture(app, name):
    kitchen = app.session_state["kitchen"]
    view = dict(workspace=app.session_state["workspace"], enabled=name == "chef" and app.toggle[0].value,
                messages=kitchen.messages, detail=None, events=[])
    if name == "chef":
        view["detail"] = kitchen.detail.model_dump(mode="json")
    else:
        for event in kitchen.events:
            item = event.copy()
            if "metrics" in item:
                item["metrics"] = item["metrics"].model_dump(mode="json", exclude_unset=True)
            view["events"].append(item)
    browser = shutil.which("google-chrome") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        entry = root / "view.py"
        entry.write_text(VIEW, encoding="utf8")
        env = {key: os.environ[key] for key in (
            "PATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
            "PANTRY_INPUT_PER_MILLION", "PANTRY_GENERATED_PER_MILLION", "PANTRY_RATE_DATE") if key in os.environ}
        env.update(PYTHON_DOTENV_DISABLED="1", HF_HUB_OFFLINE="1", ANONYMIZED_TELEMETRY="False",
                   PYTHONDONTWRITEBYTECODE="1", SMOKE_VIEW=json.dumps(view))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def get(address):
            with opener.open(address, timeout=2) as response:
                return response.read()

        children = []

        def launch(*args):
            children.append(subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))

        try:
            launch(sys.executable, "-B", "-m", "streamlit", "run", str(entry), "--server.address=127.0.0.1",
                   "--server.headless=true", "--server.fileWatcherType=none", f"--server.port={port}")
            wait_for(lambda: get(url+"/_stcore/health"))
            launch(browser, "--headless=new", "--disable-gpu", "--disable-background-networking",
                   "--disable-component-update", "--disable-sync", "--no-first-run", "--no-proxy-server",
                   "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                   "--user-data-dir="+tmp, "--remote-debugging-port=0", url)
            debug = wait_for(lambda: (root/"DevToolsActivePort").read_text().splitlines()[0])
            tab = wait_for(lambda: next(t for t in json.loads(get(f"http://127.0.0.1:{debug}/json"))
                                        if t["url"].startswith(url)))
            ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=8, suppress_origin=True)
            number = 0

            def call(method, **params):
                nonlocal number
                number += 1
                ws.send(json.dumps(dict(id=number, method=method, params=params)))
                while True:
                    reply = json.loads(ws.recv())
                    if reply.get("id") == number:
                        return reply["result"]

            call("Emulation.setDeviceMetricsOverride", width=1440, height=1650, deviceScaleFactor=1, mobile=False)
            marker = "Original ingredients" if name == "chef" else "Recent actions"
            wait_for(lambda: call("Runtime.evaluate", expression=f"document.body.innerText.includes('{marker}')",
                                  returnByValue=True)["result"].get("value"))
            time.sleep(1)
            data = base64.b64decode(call("Page.captureScreenshot", format="png")["data"])
            ws.close()
            return data
        finally:
            for proc in reversed(children):
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=10)
