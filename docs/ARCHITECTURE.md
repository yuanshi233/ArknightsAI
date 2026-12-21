# Architecture

The core owns validated state, game rules and decisions. Adapters own model traffic, storage,
and screenshot decoding. CLI and desktop call shared application use cases. Only the core
writes run history. Versioned data packs declare a game region and rules revision.

Python 3.13 is the CI baseline. Python 3.14 is accepted for local validation. Lock dependencies
with uv. Prove desktop packaging separately on a clean Windows system.
