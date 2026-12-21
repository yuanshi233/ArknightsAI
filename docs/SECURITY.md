# Security boundaries

Accept user-selected local files. Raw screenshots stay local. Online analysis requires explicit
provider selection and sends only minimized structured context to a fixed provider URL.

Read keys from a credential store or environment variable. Exclude keys, request headers,
local filesystem paths and raw exception details from run history. Validate external files.

Opt-in Windows automation runs only after the desktop application is elevated through the
standard UAC prompt. It may focus, capture and send native mouse input to the Arknights game
window. Coordinates are bounded to that window and input stops when the game is not in front.
An optional MAA worker inherits that elevation only from an explicit user start action. It
loads a user-installed MAA library from a local path and never bundles or uploads MAA
resources. Its status files contain task settings and process state only. When explicitly
started with no game window present, the elevated worker may launch the locally installed
`Arknights.exe` as a child process and wait for that unique window.
The automation adapter never injects into the game, reads process memory, modifies game files,
or bypasses Windows security controls. Captures and click logs stay local and contain no
credentials.
