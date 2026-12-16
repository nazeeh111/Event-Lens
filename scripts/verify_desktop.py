"""Operate the actual desktop webview against generated local media only."""

import json
import tempfile
import time
import traceback
from pathlib import Path
from threading import Timer

import webview

from eventlens.desktop import Dialogs
from eventlens.server import Server


def notice(msg):
    print(
        "::notice title=Desktop verification::" + str(msg).replace("%", "%25").replace("\n", " ")[:800],
        flush=True,
    )


def run():
    with tempfile.TemporaryDirectory() as d, Server(Path(d) / "test").launch() as server:
        bridge = Dialogs(server.app)
        win = webview.create_window("Event Lens test", server.url, js_api=bridge, width=1350, height=875)
        bridge._window = win
        ok = []
        finished = []

        def act():
            def wait_for(expr, seconds=80):
                limit = time.monotonic() + seconds
                while time.monotonic() < limit:
                    if win.evaluate_js(expr):
                        return
                    time.sleep(0.3)
                raise TimeoutError(expr)

            def press(item):
                win.evaluate_js(f"document.getElementById({json.dumps(item)}).click()")

            try:
                wait_for("document.querySelectorAll('#steps .step').length===2")
                press("demo")
                wait_for("document.querySelectorAll('#results .hit').length===1")
                assert win.evaluate_js(
                    "document.getElementById('answer').textContent.includes('1 observed match')"
                )
                assert win.evaluate_js("document.querySelectorAll('#citations button').length") == 2
                win.evaluate_js(
                    "document.getElementById('max').value=5; document.getElementById('max').dispatchEvent(new Event('input'))"
                )
                press("apply")
                wait_for("document.querySelectorAll('#results .hit').length===2")
                response = win.evaluate_js("document.getElementById('player').readyState")
                notice(f"Decoded player readyState {response}")
                win.evaluate_js("document.querySelector('[data-tab=coverage]').click()")
                wait_for("document.getElementById('coverage').innerText.includes('100.0%')")
                press("toLive")
                press("preview")
                wait_for("!document.getElementById('go').hidden")
                assert not server.app.monitor
                press("go")
                wait_for("document.getElementById('stats').textContent.includes('2 alerts')", 100)
                wait_for("document.getElementById('stats').textContent.includes('Stopped')")
                wait_for("document.querySelectorAll('#events .record:enabled').length===2")
                notice(
                    "Visible two-window search, citations, coverage, consent preview, paced replay and two clips passed"
                )
                ok.append(True)
            except Exception as e:
                traceback.print_exc()
                notice("UI check failed at " + str(e))
                try:
                    notice(
                        win.evaluate_js(
                            "document.getElementById('toast')?.textContent || document.body.innerText.slice(0,400)"
                        )
                    )
                except Exception:
                    pass
            finally:
                finished.append(True)
                win.destroy()

        def expire():
            if not finished:
                notice("The native desktop test timed out")
                win.destroy()

        timer = Timer(200, expire)
        timer.daemon = True
        timer.start()
        try:
            webview.start(act, debug=False, private_mode=True)
        finally:
            server.shutdown()
            timer.cancel()
        assert ok, "Desktop smoke check failed"


if __name__ == "__main__":
    run()
