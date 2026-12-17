# Setup and storage

## Check a download

Download an archive and [SHA256SUMS](https://github.com/nazeeh111/Event-Lens/releases/download/v0.1.0/SHA256SUMS) from the same [release](https://github.com/nazeeh111/Event-Lens/releases/tag/v0.1.0). Compare the matching entry before extraction.

| System | Check one file |
| --- | --- |
| macOS | `shasum -a 256 Event-Lens-macOS.zip` |
| Windows PowerShell | `Get-FileHash -Algorithm SHA256 Event-Lens-Windows.zip` |
| Linux | `sha256sum Event-Lens-Linux.tar.gz` |

The [staging workflow](../.github/workflows/stage.yml) builds from a main-branch commit and checks the Mac app, model availability, both replay trials and the file list before adding archives to the matching empty draft. Publication is a separate step. The manifest detects an incorrect file or a damaged download. The Mac archive is ad hoc signed. It does not carry an Apple developer identity or notarization. The [published download check](../.github/workflows/downloads.yml) verifies the files against the tag, installs the downloads and replays the supplied trial videos independently of the working tree.

## First run

Use the [platform instructions](../README.md#install) from a writable directory. Setup resolves a Python 3.12 runtime, installs application dependencies, and downloads and verifies local inference files. The signal-only option skips the model packages and model downloads. FFmpeg is supplied by imageio-ffmpeg. The application uses the CPU on all systems.

Windows uses the OS command interpreter, curl, tar and the PowerShell file-hash command. The desktop view needs a working WebView2 runtime. The macOS application contains a universal native launcher. First launch prepares the Python engine in the user's application support folder. Setup failures appear in `setup.log` there. Reopening retries an incomplete installation. The source launchers are an alternative to the ad hoc signed app.

Linux uses a Qt webview when available. A graphical session needs Qt's shared libraries. In minimal Ubuntu environments, missing XCB, keyboard or OpenGL libraries can prevent Qt startup. The [Linux installer check](../.github/workflows/install.yml) lists its tested packages. A browser can also host the UI on loopback.

## If a channel is missing

Check **Project & models**. **Install or repair models** explicitly uses the network. Rerun the source installer if a model library itself could not be installed. Reinstalling model files does not silently add observations to older indexes. Use **Index added channels**. A rebuild needs temporary room for both indexes. If interrupted, the active version stays searchable. **Resume rebuild** continues on the same computer.

If a webview cannot grant a device permission, select **Live alerts → Use in a browser**. Open the private link in a local browser. The app must stay open. A browser may require entering a full video path when native file dialogs are unavailable. Screen capture includes video and, if requested, microphone audio. System playback audio is not captured automatically.

If the native view cannot open at all, run the server in a terminal from the extracted folder and open its printed local URL. Keep that terminal running. Use Ctrl+C to quit.

| Platform | Local command |
| --- | --- |
| macOS or Linux source install | `.runtime/app/bin/python -m eventlens serve` |
| Windows Command Prompt | `.runtime\app\Scripts\python.exe -m eventlens serve` |

## Manual Python installation

With a fresh Python 3.12 environment and an extracted source tree, the equivalent commands are below. On Linux, also install a compatible pywebview backend such as `pywebview[qt]`.

```sh
python -m pip install ".[desktop,models]"
python -m eventlens setup
python -m eventlens doctor
python -m eventlens
```

For a locally compiled macOS window, run `sh scripts/macos.sh project` from a Git checkout with Xcode command line tools after setup. Keep `dist/Event Lens.app` in the project. The separate `sh scripts/macos.sh portable` command embeds the engine from the current commit and writes `dist/macOS/Event-Lens-macOS.zip`.

## Move a project

1. In **Project & models**, export a project to a new file. The bundle holds derived observations, example descriptors and saved rules. It does not contain original videos, model weights or retained live clips. Treat the bundle as sensitive.
2. Transfer the bundle and identical copies of the originals separately. Keep a backup until the destination has been checked.
3. On the other machine, import into an empty project, then choose **Relink** for each source. Renames and different directory layouts are fine. Event Lens verifies the content hash. Re-encoding, trimming or replacing bytes produces a different source.
4. Run **Verify files**, check coverage, open a citation, then resume any unfinished first pass. Interrupted replacement indexes stay on the original computer.

## Data locations

The project, model storage and app-managed runtime use the following per-user roots. Source installs put the runtime in `.runtime` beside the launcher. Set `EVENT_LENS_HOME` before launching to choose another root. The CLI also supports `--project PATH` before its subcommand.

| Platform | Default data root |
| --- | --- |
| macOS | `~/Library/Application Support/Event Lens` |
| Windows | `%LOCALAPPDATA%\Event Lens` |
| Linux | `$XDG_DATA_HOME/event-lens` or `~/.local/share/event-lens` |

**Delete index** removes that recording's features and interrupted replacement data. It preserves the original, named rules, transferred copies and exports. Remove saved examples by deleting the corresponding saved rules. **Delete all clips** clears app-managed live evidence in the current project. It does not reach copies you exported or backups.

For full removal, quit the application, back up anything you want to keep and remove the extracted application folder and the selected data root. Check for custom project folders and exported clips separately. The program does not erase original videos.
