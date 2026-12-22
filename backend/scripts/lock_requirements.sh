#!/usr/bin/env bash
# Regenerate the hashed dependency lockfiles after editing requirements*.txt (Parth, NFR-23).
#
#   pip install uv && ./scripts/lock_requirements.sh            # keep current pins where they still fit
#   ./scripts/lock_requirements.sh --upgrade                    # move everything to the newest allowed
#   ./scripts/lock_requirements.sh --upgrade-package fastapi    # move one package
#
# requirements.txt stays the list people edit (ranges, with the reason for each package). The .lock
# files are what CI, the Docker image and production install, so a release never changes under us.
#
# PyTorch is not in the lockfiles: PyPI's Linux wheel is the CUDA build and pulls ~3 GB of NVIDIA
# packages. requirements-torch.txt pins the CPU build from PyTorch's own index and is installed first.
set -euo pipefail
cd "$(dirname "$0")/.."

SKIP=()
for package in torch triton cuda-bindings cuda-pathfinder cuda-toolkit \
    nvidia-cublas nvidia-cudnn-cu13 nvidia-cuda-cccl nvidia-cuda-cupti nvidia-cuda-nvrtc \
    nvidia-cuda-runtime nvidia-cufft nvidia-cufile nvidia-cusolver nvidia-cusparse \
    nvidia-cusparselt-cu13 nvidia-nccl-cu13 nvidia-nvjitlink nvidia-nvshmem-cu13 nvidia-nvtx; do
    SKIP+=(--no-emit-package "$package")
done

# Only the pin: the index URL in that file must not become the index for everything else.
TORCH_PIN="$(mktemp)"
trap 'rm -f "$TORCH_PIN"' EXIT
grep '^torch==' requirements-torch.txt > "$TORCH_PIN"

compile() {
    uv pip compile "$1" --output-file "$2" --python-version 3.11 --universal --generate-hashes \
        --constraint "$TORCH_PIN" --custom-compile-command ./scripts/lock_requirements.sh \
        --no-emit-index-url --quiet "${SKIP[@]}" "${@:3}"
}

compile requirements.txt requirements.lock "$@"
# The development lock starts from the runtime one, so both always agree on shared packages.
compile requirements-dev.txt requirements-dev.lock --constraint requirements.lock "$@"

if grep -qE '^(nvidia|cuda|torch)' requirements.lock requirements-dev.lock; then
    echo "A GPU package reached a lockfile: add it to SKIP in $0" >&2
    exit 1
fi
