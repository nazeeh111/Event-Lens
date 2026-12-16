"""Operate the actual desktop webview against generated local media only."""

import json
import sys
import tempfile
import time
import traceback
from pathlib import Path
from threading import Timer
from types import SimpleNamespace

import webview

from eventlens import media
from eventlens.desktop import Dialogs
from eventlens.server import Server


def notice(msg):
    print(
        "::notice title=Desktop verification::" + str(msg).replace("%", "%25").replace("\n", " ")[:800],
        flush=True,
    )


def run(visual=None):
    with tempfile.TemporaryDirectory() as d, Server(Path(d) / "test").launch() as server:
        bridge = Dialogs(server.app)
        win = webview.create_window("Event Lens test", server.url, width=1350, height=875)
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
                read(
                    "window.lensStart=performance.now();"
                    "document.getElementById('player').addEventListener('canplay',()=>{"
                    "if(!window.lensPlayable)window.lensPlayable=performance.now()-window.lensStart});true"
                )
                press("demo")
                wait_for("document.querySelectorAll('#results .hit').length===1")
                assert read("document.getElementById('answer').textContent.includes('1 observed match')")
                wait_for("document.querySelectorAll('#citations button').length===2")
                wait_for("!!window.lensPlayable")
                notice(
                    "Sample click to first canplay ms " + str(read("Math.round(window.lensPlayable)"))
                )
                read(
                    "document.getElementById('query').value='flash after tone within 1.75 seconds';"
                    "document.getElementById('query').dispatchEvent(new Event('input'));"
                    "document.getElementById('lookup').requestSubmit();true"
                )
                wait_for(
                    "document.getElementById('max').value==='1.75' && !document.getElementById('lookup').hasAttribute('aria-busy')"
                )
                assert read("document.querySelectorAll('#results .hit').length===1")
                read(
                    "document.getElementById('max').value=5; document.getElementById('max').dispatchEvent(new Event('input'))"
                )
                read("document.getElementById('lookup').requestSubmit();true")
                wait_for("document.querySelectorAll('#results .hit').length===2")
                assert read("document.getElementById('max').value==='5'")
                notice("Find retained the timing edit on an unchanged natural-language query")
                read(
                    "window.lensWarm=performance.now();"
                    "document.getElementById('player').addEventListener('seeked',()=>{"
                    "if(document.getElementById('player').currentTime>10 && !window.secondPlayable)"
                    "window.secondPlayable=performance.now()-window.lensWarm});"
                    "document.getElementById('player').muted=true;"
                    "document.querySelectorAll('#results .hit')[1].click();true"
                )
                wait_for("!!window.secondPlayable")
                notice(
                    "Second match click to seeked ms " + str(read("Math.round(window.secondPlayable)"))
                )
                read("document.querySelectorAll('#results .hit')[0].click();true")
                wait_for(
                    "!document.getElementById('player').seeking && document.getElementById('player').currentTime<6"
                )
                wait_for("document.getElementById('player').readyState>=1", 45)
                notice(
                    "Local WebM fallback "
                    + str(read("document.getElementById('player').src.startsWith('blob:')"))
                )
                read(
                    "document.getElementById('player').muted=true;document.getElementById('playRange').click();true"
                )
                wait_for(
                    "document.getElementById('player').currentTime > 0.45 && document.getElementById('player').currentTime < 6 && document.getElementById('player').videoWidth > 0",
                    20,
                )
                read("document.querySelector('[data-tab=coverage]').click()")
                wait_for("document.getElementById('coverage').innerText.includes('100.0%')")
                read("document.querySelector('[data-tab=answers]').click()")
                read("document.getElementById('askForm').requestSubmit()")
                wait_for("document.querySelectorAll('#reply .hit').length===4")
                print("The two occurrences produced four linked observations")
                press("toLive")
                read(
                    "window.lensAlerts=[];"
                    "new MutationObserver(records=>{for(const r of records)for(const n of r.addedNodes)"
                    "window.lensAlerts.push(n.textContent)}).observe(document.getElementById('notices'),{childList:true});true"
                )
                press("preview")
                wait_for("!document.getElementById('go').hidden")
                assert not server.app.monitor
                press("go")
                wait_for("document.getElementById('stats').textContent.includes('2 alerts')", 100)
                wait_for("document.getElementById('stats').textContent.includes('Stopped')")
                wait_for("document.querySelectorAll('#events .record:enabled').length===2")
                assert read("window.lensAlerts.length===2 && new Set(window.lensAlerts).size===2")
                press("handoff")
                wait_for(
                    "document.getElementById('localLink').open && document.getElementById('linkValue').value.includes('&rule=')"
                )
                press("linkDone")
                wait_for("!document.getElementById('linkValue').value")
                assert server.app.monitor is None and not server.app.previews
                assert server.app._handoff[2]["rule"]["within_ms"] == 5000
                notice("Browser handoff preserved timing without recording consent")
                read("document.querySelector('[data-view=search]').click();true")
                press("like")
                wait_for("document.querySelector('#steps label')?.textContent.includes('1 positive')")
                press("more")
                wait_for("document.querySelector('#steps label')?.textContent.includes('2 positive')")
                press("less")
                wait_for("document.querySelector('#steps label')?.textContent.includes('1 negative')")
                read(
                    "Array.from(document.querySelectorAll('#steps button')).find(b=>b.textContent.includes('Undo last negative')).click();true"
                )
                wait_for("document.querySelector('#steps label')?.textContent.includes('0 negative')")
                press("exclude")
                read(
                    "window.exclusion=document.querySelector('#exclusions select');window.exclusion.value='frame';window.exclusion.dispatchEvent(new Event('change'));true"
                )
                wait_for(
                    "document.querySelector('#exclusions label')?.textContent.includes('1 positive')"
                )
                notice("Added and removed frame examples and attached a frame to an exclusion")
                notice(
                    "Visible two-window search, citations, coverage, consent preview, paced replay and two clips passed"
                )
                if visual is not None:
                    # Supply controlled file-dialog responses instead of opening
                    # a system picker or interacting with personal media.
                    target = Path(d) / "local result.mp4"
                    chosen = iter([(str(visual.resolve()),), str(target)])
                    bridge._window = SimpleNamespace(create_file_dialog=lambda *a, **k: next(chosen))
                    press("add")
                    wait_for("document.querySelectorAll('#sources .item b').length===2")
                    wait_for(
                        "document.getElementById('job').hidden && Array.from(document.querySelectorAll('#sources small')).filter(s=>s.textContent.includes('ready')).length===2"
                    )
                    assert not server.app.job.get("error")
                    read(
                        "Array.from(document.querySelectorAll('#sources .item')).find(b=>b.textContent.includes('object-text.mp4')).click();true"
                    )
                    wait_for("document.getElementById('playerName').textContent==='object-text.mp4'")
                    read(
                        "document.getElementById('query').value='scene:a dog in the snow';"
                        "document.getElementById('query').dispatchEvent(new Event('input'));"
                        "document.getElementById('lookup').requestSubmit();true"
                    )
                    wait_for(
                        "document.querySelector('#steps .score input')!==null && !document.getElementById('lookup').hasAttribute('aria-busy')"
                    )
                    read(
                        "window.cutoff=document.querySelector('#steps .score input');window.cutoff.value=1;window.cutoff.dispatchEvent(new Event('input'));true"
                    )
                    press("apply")
                    wait_for(
                        "document.querySelector('#ranked .hit')!==null && document.getElementById('playerName').textContent.startsWith('Suggestion')"
                    )
                    assert read(
                        "document.getElementById('answer').textContent.includes('0 observed matches') && document.querySelectorAll('#results .hit').length===0"
                    )
                    assert read("document.getElementById('suggestionMode').dataset.mode==='moment'")
                    for mode in ("peaks", "moment"):
                        press("suggestionMode")
                        wait_for(
                            f"document.querySelector('#suggestionMode')?.dataset.mode==='{mode}' && document.querySelector('#ranked .hit')!==null"
                        )
                    assert read(
                        "document.querySelectorAll('#ranked .hit').length===1 && document.querySelectorAll('#results .hit').length===0"
                    )
                    press("export")
                    wait_for(
                        "document.getElementById('toast').textContent.includes('Saved local result.mp4')"
                    )
                    assert target.is_file()
                    assert media.probe(target)["duration"] > 0
                    notice(
                        "Added a video and exported an uncounted review candidate through simulated dialog responses"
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
                            "JSON.stringify(['currentTime','seeking','paused','readyState','videoWidth','muted'].map(k=>[k,document.getElementById('player')?.[k]]))"
                        )
                    )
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

        timer = Timer(300, expire)
        timer.daemon = True
        timer.start()
        try:
            webview.start(act, debug=False, private_mode=True)
        finally:
            server.shutdown()
            timer.cancel()
        assert ok, "Desktop smoke check failed"


if __name__ == "__main__":
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
