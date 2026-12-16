"""Operate the actual desktop webview against generated local media only."""

import json
import sys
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

        def read(expression):
            if sys.platform != "win32":
                # pywebview.evaluate_js wraps its argument with eval. Retain
                # the real CSP on WKWebView by using the native raw evaluator.
                value = win.run_js(expression)
                if isinstance(value, str):
                    try:
                        return json.loads(value)
                    except ValueError:
                        pass
                return value
            return win.evaluate_js(expression)

        def act():
            def wait_for(expr, seconds=80):
                limit = time.monotonic() + seconds
                while time.monotonic() < limit:
                    if read(expr):
                        return
                    time.sleep(0.3)
                raise TimeoutError(expr)

            def press(item):
                read(f"document.getElementById({json.dumps(item)}).click()")

            try:
                wait_for("document.querySelectorAll('#steps .step').length===2")
                press("demo")
                wait_for("document.querySelectorAll('#results .hit').length===1")
                assert read("document.getElementById('answer').textContent.includes('1 observed match')")
                wait_for("document.querySelectorAll('#citations button').length===2")
                read(
                    "document.getElementById('max').value=5; document.getElementById('max').dispatchEvent(new Event('input'))"
                )
                press("apply")
                wait_for("document.querySelectorAll('#results .hit').length===2")
                wait_for("document.getElementById('player').readyState>=1", 45)
                response = read("document.getElementById('player').readyState")
                notice(f"Initial player readyState {response}")
                notice(
                    "Local WebM fallback "
                    + str(read("document.getElementById('player').src.startsWith('blob:')"))
                )
                read(
                    "document.getElementById('player').muted=true;document.getElementById('playRange').click();true"
                )
                wait_for(
                    "document.getElementById('player').currentTime > 0.45 && document.getElementById('player').videoWidth > 0",
                    20,
                )
                notice("Decoded video advanced in the native player")
                read("document.querySelector('[data-tab=coverage]').click()")
                wait_for("document.getElementById('coverage').innerText.includes('100.0%')")
                read("document.querySelector('[data-tab=answers]').click()")
                read("document.getElementById('askForm').requestSubmit()")
                wait_for("document.querySelectorAll('#reply .hit').length===4")
                notice("The two occurrences produced four linked observations")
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
                notice(
                    "UI check failed at "
                    + str(e)
                    + " line "
                    + str(traceback.extract_tb(e.__traceback__)[-1].lineno)
                )
                try:
                    notice(
                        read(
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
