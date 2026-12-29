# Capability manifest

`src/i_love_open_converter/capabilities.json` is the versioned, first-party
contract for the operations available in an image. The `full` compatibility
image is the default. Build-time `full`, `images`, `pdf`, and `custom` profiles
produce a profile-specific copy of this contract. Each copy records its profile,
selected packs, and included dependency closure, so the web app and worker can
load only the capabilities installed in that image.

Each operation declares its stable ID, user-facing name in English and Brazilian
Portuguese, product, capability pack, status, hard-coded worker handler,
registered runtime modules, route template and static assets, and input
constraints. Pack records describe Python packages, system packages,
executables, models, assets, supported Linux architectures, and worker network
policy. The shared runtime describes common packages and assets.

The JSON file may select only module IDs and handler IDs that are registered in
`feature_runtime.py`. It cannot provide a Python module path, import a module
from a writable directory, or install code. Runtime module paths and their
exported symbols stay in source control.

At startup, the web app reads the packaged manifest, loads only the registered
modules required by the selected profile, and checks that every feature route
has a contract entry. It uses the manifest for route registration and the API
operation allow-list. The home page receives the same operation and route data
to filter its catalog. An unsupported API operation is rejected before any job
or uploaded file is persisted.

Both processes intersect the optional [operation allowlist](../deployment-profiles.md#limit-the-tools-available-to-users)
with the installed operations. The web process stores the effective operation
IDs in SQLite when it starts. The worker compares its own set before recovering
interrupted jobs and again inside each claim transaction. A mismatch stops
processing without claiming queued jobs. This assumes the supported deployment
topology of one web service and one worker sharing one data directory.

The worker reads the same packaged manifest. It resolves each queued operation
to the manifest's handler and loads only that operation's registered modules. A
job that was persisted for a capability missing from the running image is
marked unavailable with a safe message; the worker continues to the next job.
This also makes an image upgrade safe when the persistent queue contains work
from an older profile.

The manifest is package data and sits beside the loader in the installed Python
package. A missing, malformed, or incompatible manifest prevents startup with
an actionable error. The app and worker in Compose must use the same image tag
so they read the same contract.

The manifest does not define a third-party plugin API. New first-party
operations still need reviewed source code, tests, locked dependencies, and a
registered handler/module before a profile can include them.
