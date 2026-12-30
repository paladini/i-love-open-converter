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

## Trained assets and the opt-in build check

The `models` field inventories known trained assets installed by a pack, not
only models used by an enabled operation. The OpenCV wheel includes Haar
classifier files even in the scanner pack. PDF Office export installs that
wheel through `pdf2docx`. The OCR pack installs English and Portuguese
Tesseract trained data. The background, summary and translation packs install
their respective neural models. The profile selection includes models from
transitive pack dependencies as well as selected packs.

| Pack or dependency | Known model or trained data | Current opt-in policy |
| --- | --- | --- |
| `image-to-pdf`, `pdf-office-export` | Haar classifier files shipped by OpenCV. Scanner and Office export install them without necessarily using them. Automatic face and plate detection have been removed. | Rejected. |
| `image-background` | U2NetP for background removal. | Rejected. |
| `pdf-ocr` | Tesseract English and Portuguese trained data. | Rejected, including when pulled in by another pack. |
| `pdf-summary`, `pdf-translation` | FLAN-T5 and Argos translation models. | Rejected, including their OCR dependency. |
| `image-raster`, `pdf-core`, `document-runtime` | No known trained assets in the reviewed packages and dependency closure. | Accepted after dependency and payload checks. |
| All remaining packs | Not yet reviewed for this policy. | Rejected until separately reviewed. |

Classical edge detection and image transforms are not classified as trained
models merely because they use OpenCV. The wheel's included classifiers still
need to be accounted for in an image that installs that wheel.

For a conservative, opt-in check during the transition, build with
`--build-arg REQUIRE_MODEL_FREE=1`. The default remains `0` for compatibility.
The check currently accepts Essentials and a custom `image-raster` selection.
It rejects every unreviewed pack, including dependencies, and checks the Python
lockfile dependency closure and system packages against a reviewed allowlist.
Custom `pdf-core` currently selects `pdf-forms` and OCR for compatibility, so
it is rejected under this opt-in policy. The check does not strip packages or
silently disable operations. Its output records `require_model_free` in the
profile selection.

The image build also checks known inference modules, the Tesseract executable,
and known model file patterns in the application environment and standard
asset locations. This targeted check does not prove that all files or native
libraries contain no trained data. Add evidence and tests before expanding the
reviewed boundary. Model-free does not mean offline: network isolation is a
separate concern. This policy does not change existing published profiles,
versions or tags.
