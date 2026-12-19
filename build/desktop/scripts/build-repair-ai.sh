#!/bin/bash
# Build the pinned baseline x86-64 llama.cpp server and fetch the pinned
# Qwen2.5 0.5B Instruct model used by Aether Repair. Outputs stay in
# /opt/aether/build/repair-ai; nothing is installed into the image here.
set -euo pipefail
if [ "${AETHER_REPAIR_AI_NS:-}" != 1 ]; then
    exec unshare --mount --propagation private env AETHER_REPAIR_AI_NS=1 bash "$0"
fi
base=/opt/aether
root=$base/desktop-system
work=$base/build/repair-ai
source_tree=$base/sources/llama.cpp-repair
source_tar=$source_tree/llama.cpp.tar.gz
source_sha=dbc523f59e43c2d4ade94450745c3d6e4e5584191c55c8f78f871a6d438ed3ff
source_url=https://github.com/ggml-org/llama.cpp/archive/2145525a4081d66ff1a87cf43ef809f95a85ac0c.tar.gz
model_url=https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf
model_sha=74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db
model_bytes=491400032
mkdir -p "$work/engine" "$work/obj" "$source_tree"

if [ ! -f "$source_tree/CMakeLists.txt" ]; then
    if [ ! -f "$source_tar" ]; then
        curl -L --fail --retry 3 -o "$source_tar" "$source_url"
    fi
    printf '%s  %s\n' "$source_sha" "$source_tar" | sha256sum -c -
    tar xzf "$source_tar" --strip-components=1 -C "$source_tree"
fi

if [ ! -x "$work/engine/llama-server" ]; then
    for d in dev proc sys; do
        mount --rbind "/$d" "$root/$d"
        mount --make-rslave "$root/$d"
    done
    mount -t tmpfs tmpfs "$root/run"
    mkdir -p "$root/run/repair-source" "$root/run/repair-build"
    mount --bind "$source_tree" "$root/run/repair-source"
    mount --bind "$work/obj" "$root/run/repair-build"
    chroot "$root" cmake -S /run/repair-source -B /run/repair-build -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DGGML_NATIVE=OFF -DGGML_BMI2=OFF -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_AVX512=OFF \
        -DGGML_FMA=OFF -DGGML_F16C=OFF -DGGML_SSE42=OFF -DGGML_OPENMP=OFF \
        -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_CURL=OFF \
        -DCMAKE_C_FLAGS='-O2 -march=x86-64 -mtune=generic' \
        -DCMAKE_CXX_FLAGS='-O2 -march=x86-64 -mtune=generic'
    chroot "$root" cmake --build /run/repair-build --target llama-server --parallel "$(nproc)"
    test -x "$work/obj/bin/llama-server"
    cp -a "$work/obj/bin/llama-server" "$work/engine/"
    for library in "$work/obj/bin/"*.so*; do
        [ -e "$library" ] && cp -a "$library" "$work/engine/"
    done
    chmod 0755 "$work/engine/llama-server"
fi

if [ ! -f "$work/model.gguf" ] || [ "$(stat -c%s "$work/model.gguf")" != "$model_bytes" ] \
        || ! printf '%s  %s\n' "$model_sha" "$work/model.gguf" | sha256sum -c - >/dev/null 2>&1; then
    rm -f "$work/model.gguf" "$work/model.gguf.part"
    curl -L --fail --retry 3 -o "$work/model.gguf.part" "$model_url"
    test "$(stat -c%s "$work/model.gguf.part")" = "$model_bytes"
    printf '%s  %s\n' "$model_sha" "$work/model.gguf.part" | sha256sum -c -
    mv "$work/model.gguf.part" "$work/model.gguf"
fi

printf '{"llama_cpp_commit":"2145525a4081d66ff1a87cf43ef809f95a85ac0c","llama_cpp_tar_sha256":"%s","model_sha256":"%s","model_bytes":%s}\n' \
    "$source_sha" "$model_sha" "$model_bytes" > "$work/build.json"
ls -l "$work/engine" "$work/model.gguf"
echo 'AETHER_REPAIR_AI_BUILD_PASS'
