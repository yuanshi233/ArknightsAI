# Security boundaries

Accept user-selected local files. Raw screenshots stay local. Online analysis requires explicit
provider selection and sends only minimized structured context to a fixed provider URL.

Read keys from a credential store or environment variable. Exclude keys, request headers,
local filesystem paths and raw exception details from run history. Validate external files.
