---
name: install-pypto-stack
description: Use when activating a task-selected environment and verifying pinned PyPTO compiler and runtime components before model or serving validation.
---

# Install the Selected PyPTO Stack

Use the task's selected PyPTO source, package metadata and environment contract
as the version authority. Resolve their roots and activation mechanism from task
inputs; this skill does not assume a checkout layout or a particular launcher.
Do not take pins from an unrelated local installation. If the required
activation mechanism is missing or ineffective, report the concrete gap rather
than creating or replacing an environment. Install only in the selected
environment, outside the system interpreter and any restricted delivery package.

## Verify environment and source identity

Confirm the PyPTO source revision or package digest matches the task manifest;
when a source distribution contains a separate runtime component, verify that
component against its declared revision as well. Record complete revisions.
Activate the selected environment through its declared mechanism and verify
that the interpreter and package installer resolve inside it. Do not mistake a
previously activated shell environment for an effect of the activation step.
Use that interpreter's `python -m pip` throughout.

Read the complete PTO-ISA revision (e.g., from the runtime submodule's
`pto_isa.pin`), `PTOAS_VERSION` (e.g., from `toolchain/versions.env` in the
PyPTO source), and applicable package digests from the task's version manifest.
Missing or malformed pins, unsupported Python/architecture wheels or unmet
source requirements are gaps to resolve; do not substitute the newest release.

## Install the selected versions

1. From the verified PyPTO root, install `python -m pip install -e ".[dev]"`.
   If stale build state requires a clean rebuild, move the confirmed local build
   directory aside first; preserve user changes and unrelated worktrees.
2. Obtain the task-selected PTO-ISA source outside the delivery package, check
   out or unpack the declared revision and verify its identity. Reuse only a
   matching clean source; use an independent directory instead of overwriting
   mismatched local work. From the PyPTO runtime source selected by the task,
   install:

   ```bash
   PTO_ISA_ROOT=<verified-pto-isa-root> python -m pip install -v .
   ```

   This installs the selected Simpler runtime. Handle stale local runtime build
   directories with the same preservation rule.
3. Download the pinned `PTOAS_VERSION` wheel from
   `https://github.com/hw-native-sys/PTOAS/releases` (outside the delivery
   package), matching the active interpreter's Python ABI (`cp<major><minor>`)
   and Linux architecture (`uname -m`, e.g. `aarch64` or `x86_64`).

   Release assets follow the tag URL
   `https://github.com/hw-native-sys/PTOAS/releases/download/${PTOAS_VERSION}/ptoas-${PTOAS_VERSION#v}-cp${PY_TAG}-cp${PY_TAG}-manylinux_2_34_${ARCH}.whl`
   (query `https://api.github.com/repos/hw-native-sys/PTOAS/releases/tags/${PTOAS_VERSION}`
   to confirm the exact asset filename and its published `sha256` digest when
   multiple Python ABIs or manylinux tags exist):

   ```bash
   # Example: resolve exact wheel URL & digest for the active Python ABI and arch
   PTOAS_VERSION=<pinned-tag>          # e.g. v0.65 from toolchain/versions.env
   PY_TAG=$(python -c 'import sys; print(f"{sys.version_info.major}{sys.version_info.minor}")')
   ARCH=$(uname -m)
   WHEEL_NAME="ptoas-${PTOAS_VERSION#v}-cp${PY_TAG}-cp${PY_TAG}-manylinux_2_34_${ARCH}.whl"
   WHEEL_DIR=<external-download-dir>
   mkdir -p "$WHEEL_DIR"

   curl -fL --retry 3 --connect-timeout 10 \
     -o "${WHEEL_DIR}/${WHEEL_NAME}.partial" \
     "https://github.com/hw-native-sys/PTOAS/releases/download/${PTOAS_VERSION}/${WHEEL_NAME}"
   mv -- "${WHEEL_DIR}/${WHEEL_NAME}.partial" "${WHEEL_DIR}/${WHEEL_NAME}"
   ```

   Verify the downloaded wheel's SHA-256 digest before installing: use the
   manifest's pinned digest (`PTOAS_SHA256_<ARCH>` in `toolchain/versions.env`
   when matching its documented Python ABI) or the asset's published `sha256`
   digest from the GitHub Releases API (`releases/tags/${PTOAS_VERSION}`), and
   record the digest origin. If the pinned release does not ship a wheel for
   the active Python ABI or architecture, report the concrete gap instead of
   substituting another release. Install the exact verified wheel file:

   ```bash
   python -m pip install --force-reinstall --no-deps "${WHEEL_DIR}/${WHEEL_NAME}"
   ```

Do not let pip choose a different compiler/runtime version implicitly.

## Verify the installed stack

In the same environment, import `pypto` and `simpler`, confirm the installed
`ptoas` package version (`importlib.metadata.version("ptoas")`) and `ptoas`
binary path (`which ptoas`, `ptoas --version`) match `PTOAS_VERSION`, and
inspect actual import/install origins. PyPTO must come from the selected source
or package, Simpler from its pinned runtime source, PTO-ISA from the recorded
revision, and PTOAS from the verified wheel downloaded from
`https://github.com/hw-native-sys/PTOAS/releases`.

Save environment identity, Python version, component versions/origins, PyPTO and
ISA revisions, wheel name/digest, commands and exit codes in external task
evidence.
An installation or identity failure does not authorize model implementation,
NPU verification or final delivery acceptance under this workflow. The final
package records the verified PyPTO identity wherever the task requires it;
wheels, toolchain sources and installation caches stay external.

As a final runtime identity check, when `_task_interface` is installed, compare
`_task_interface.__build_commit__` with the selected runtime checkout revision.
Treat a missing attribute or mismatch as a failed verification rather than
assuming that a source checkout proves the installed extension is current. If a
runtime build reports `multiple outputs aren't (yet?) supported by depslog`,
check that the active environment is not using the old system `ninja` 1.8.2 and
install a newer compatible `ninja` package in that environment before retrying.

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
