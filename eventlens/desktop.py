"""Open the workbench in the operating system webview."""

import contextlib
import sys
import webbrowser
from pathlib import Path

from .bridge import Native, page
from .models import data_dir
from .server import Server
from .service import Service


class Dialogs(Native):
    _window = None

    def __init__(self, service):
        super().__init__(service)
        service.chooser = self.choose

    def choose(self, purpose):
        import webview

        types = {
            "index": "Videos (*.mp4;*.mkv;*.webm;*.mov;*.m4v;*.avi;*.ts;*.mpeg;*.mpg;*.flv;*.wmv;*.ogv)",
            "restore": "Event Lens (*.eventlens)",
            "transfer": "Event Lens (*.eventlens)",
            "export": "Video (*.mp4)",
        }
        save = purpose in ("transfer", "export")
        enum = getattr(webview, "FileDialog", None)
        if enum:
            mode = enum.SAVE if save else enum.OPEN
        else:
            mode = webview.SAVE_DIALOG if save else webview.OPEN_DIALOG
        options = dict(
            allow_multiple=purpose == "index", file_types=(types.get(purpose, types["index"]),)
        )
        if save:
            options["save_filename"] = "Evidence.mp4" if purpose == "export" else "Review.eventlens"
        value = self._window.create_file_dialog(mode, **options)
        return [value] if isinstance(value, str) else list(value or [])


def main(folder=None):
    folder = Path(folder) if folder else data_dir() / "project"
    with contextlib.ExitStack() as cleanup:
        try:
            server = cleanup.enter_context(Server(folder).launch())
            cleanup.callback(server.shutdown)
            service = server.app
            target = dict(url=server.url)
        except PermissionError:
            service = Service(folder)
            cleanup.callback(service.shutdown)
            target = dict(html=page())
        try:
            import webview
        except ImportError:
            if "url" not in target:
                raise RuntimeError("Install the desktop extra to use the embedded view")
            print(
                "Install event-lens[desktop] for a native window. Opening local browser.",
                file=sys.stderr,
            )
            webbrowser.open(target["url"])
            try:
                import threading

                threading.Event().wait()
            except KeyboardInterrupt:
                pass
            return
        dialogs = Dialogs(service)
        cleanup.callback(dialogs._close_link)
        dialogs._window = webview.create_window(
            "Event Lens",
            **target,
            js_api=dialogs if "html" in target else None,
            width=1350,
            height=870,
            min_size=(840, 620),
            background_color="#f9faf7",
        )
        webview.start(private_mode=True, debug=False)
