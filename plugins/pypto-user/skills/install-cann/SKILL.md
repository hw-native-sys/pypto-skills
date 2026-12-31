---
name: install-cann
description: Use when installing, activating, and verifying a pinned CANN Toolkit, device-specific Ops, and NNAL on an Ascend Linux serving host.
---

# Install CANN

Use the version and destination selected for the serving task. Choose a writable persistent prefix for a local installation. Reuse a matching installation if its metadata and activation checks pass. Use a fresh prefix if an existing installation is needed by another workload.

## Identify the host and packages

Run `uname -m` and `npu-smi info`. If the chip family is unclear, query a board with `npu-smi info -t board -i 0 -c 0`. Atlas A3 can report `Ascend910` with NPU Name `9392`. Select `A3-ops` for Atlas A3 and `910b-ops` for Atlas A2. All three packages must match the target architecture and release. Check the host driver prerequisites for the chosen release, the available Python and pip, and space for both the archives and the installation. The 9.2.1 aarch64 A3 archives total about 4 GiB and the installed stack uses about 11 GiB, with additional space needed during extraction. [Ascend chip identification](https://mindstudio-docs-2610.readthedocs.io/zh-cn/latest/msot/docs/en/quick_start/get_chip_soc_type/), [Huawei CANN installation guide](https://www.hiascend.com/doc_center/source/en/CANNCommunityEdition/910/softwareinst/instg/instg_0008.html)

## Download and check

The following is the 9.2.1 aarch64 example. Set the destination and Ops package for the host. For another CANN release, confirm the archive names and installer options against that release's documentation. [vLLM-Ascend 9.2.1 setup](https://docs.vllm.ai/projects/ascend/en/v0.30.0/getting_started/installation.html)

```bash
cann_root="$PWD/ascend-9.2.1"
download_dir="$PWD/.cann-9.2.1-downloads"
ops=A3-ops
base='https://ascend-repo.obs.cn-east-2.myhuaweicloud.com/CANN/CANN%209.2.1'

(
  set -e
  mkdir -p "$download_dir"
  cd "$download_dir"
  for part in toolkit "$ops" nnal; do
    pkg="Ascend-cann-${part}_9.2.1_linux-aarch64.run"
    if [ ! -f "$pkg" ]; then
      curl -fL --retry 3 --connect-timeout 10 --speed-limit 1024 --speed-time 45 \
        --continue-at - --referer 'https://www.hiascend.com/' \
        --output "$pkg.partial" "$base/$pkg"
      mv -- "$pkg.partial" "$pkg"
    fi
    bash "./$pkg" --check
  done
)
```

Proceed after all three checks succeed. Preserve partial files across interruptions. If the proxy is the bottleneck and direct HTTPS is available, resume against the same URL with `--noproxy ascend-repo.obs.cn-east-2.myhuaweicloud.com`. If large responses repeatedly stall, fetch smaller byte ranges, validate each HTTP 206 response's `Content-Range`, concatenate the ranges in byte order, and run the archive check on the complete file. Replace any archive that fails its integrity check.

## Install in order

Use a shell with the selected Python environment and the host driver libraries available. If startup loads an older CANN release, remove its entries from `PATH`, `LD_LIBRARY_PATH`, and `PYTHONPATH` in the install or serving shell. Activate the new Toolkit before installing NNAL. The example uses the benchmark's sharing flags. `--quiet` accepts the installer EULA, and `--install-for-all` sets permissions for all users.

```bash
(
  set -e
  mkdir -p "$cann_root"
  cd "$download_dir"
  bash ./Ascend-cann-toolkit_9.2.1_linux-aarch64.run \
    --full --quiet --install-for-all --install-path="$cann_root"
  bash "./Ascend-cann-${ops}_9.2.1_linux-aarch64.run" \
    --install --type=toolkit --quiet --install-for-all --install-path="$cann_root"
  source "$cann_root/cann/set_env.sh"
  bash ./Ascend-cann-nnal_9.2.1_linux-aarch64.run \
    --install --quiet --install-for-all --install-path="$cann_root"
)
```

If installation stops partway through, check the failing component's installer log and the metadata already written in the selected prefix before retrying.

## Activate and verify

After activating the serving Python environment, source both files in the shell that will launch vLLM-Ascend. Verify that the active Toolkit and ATB resolve to the selected prefix, that the installed Ops package matches the host, and that all three components report the requested release.

```bash
source "$cann_root/cann/set_env.sh" &&
source "$cann_root/nnal/atb/set_env.sh" &&
test "$(realpath "$ASCEND_HOME_PATH")" = "$(realpath "$cann_root/cann")" &&
grep -x 'version=9.2.1' "$ASCEND_HOME_PATH/aarch64-linux/ascend_toolkit_install.info" &&
grep -x 'version=9.2.1' "$ASCEND_HOME_PATH/aarch64-linux/ascend_ops_install.info" &&
grep -Fx "package_name=Ascend-cann-${ops}" "$ASCEND_HOME_PATH/aarch64-linux/ascend_ops_install.info" &&
grep -Ex '[[:space:]]*Ascend-cann-atb[[:space:]]*:[[:space:]]*9\.2\.1[[:space:]]*' \
  "$cann_root/nnal/atb/latest/version.info" &&
case "$(realpath "$ATB_HOME_PATH/lib/libatb.so")" in
  "$(realpath "$cann_root/nnal/atb")"/*)
    test -r "$ATB_HOME_PATH/lib/libatb.so" && echo "ATB library found"
    ;;
  *) false ;;
esac
```

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
