# Architecture

The core owns validated state, game rules and decisions. Adapters own model traffic, storage,
and screenshot decoding. CLI and desktop call shared application use cases. Only the core
writes run history. Versioned data packs declare a game region and rules revision.

On Windows, the optional automation adapter runs inside the elevated Python sidecar. It
locates the unique Arknights window, recovers foreground focus, captures pixels and sends
native mouse input bounded to that window. The sidecar exposes status, capture, OCR
observation, click and bounded startup-advance RPCs. Game state, strategy and execution remain
separate: every click follows recognized UI evidence.

Full-run automation uses an optional worker that calls a locally installed MAA C API. The
worker loads MAA resources from the existing installation, attaches that engine to the same
game window and runs its Roguelike task. When no game window exists, an elevated worker may
start the locally installed `Arknights.exe` and wait for that exact window. MAA binaries and
templates are not redistributed in this repository or installer. Worker state and stop requests use local JSON files under the
application data directory; no API credentials or screenshots are written there.

Python 3.13 is the CI baseline. Python 3.14 is accepted for local validation. Lock dependencies
with uv. Prove desktop packaging separately on a clean Windows system.
