#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
chmod +x sjtu
[ "$(uname -sm)" = "Linux x86_64" ] || { echo '仅支持 Linux x86_64'; exit 1; }

# Use a complete existing interpreter when available. Ubuntu can ship without ensurepip.
if [ "${SJTU_BOOTSTRAP:-}" != force ] && ! command -v uv >/dev/null 2>&1 &&
   python3.12 -c 'import venv, ensurepip' 2>/dev/null; then
    exec python3.12 -Xutf8 -B setup.py "$@"
fi
if [ "${SJTU_BOOTSTRAP:-}" = force ] || ! command -v uv >/dev/null 2>&1; then
    mkdir -p .runtime/bin
    if [ ! -x .runtime/bin/uv ]; then
        echo '正在准备独立运行环境（uv 0.9.26）…'
        temp=$(mktemp -d .runtime/download.XXXXXXXX)
        trap 'rm -rf "$temp"' EXIT
        url='https://files.pythonhosted.org/packages/38/16/a07593a040fe6403c36f3b0a99b309f295cbfe19a1074dbadb671d5d4ef7/uv-0.9.26-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl'
        if command -v curl >/dev/null; then
            curl --proto '=https' -fLsS --retry 2 --max-time 360 "$url" -o "$temp/uv.zip"
        else
            wget -q -O "$temp/uv.zip" "$url"
        fi
        echo "b7e89798bd3df7dcc4b2b4ac4e2fc11d6b3ff4fe7d764aa3012d664c635e2922  $temp/uv.zip" | sha256sum -c -
        if command -v unzip >/dev/null; then
            unzip -p "$temp/uv.zip" uv-0.9.26.data/scripts/uv > "$temp/uv"
        else
            python3 -c 'import zipfile,sys;sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read("uv-0.9.26.data/scripts/uv"))' "$temp/uv.zip" > "$temp/uv"
        fi
        chmod 700 "$temp/uv"
        mv "$temp/uv" .runtime/bin/uv
        rm -rf "$temp"
        trap - EXIT
    fi
    export PATH="$PWD/.runtime/bin:$PATH"
fi
export UV_PYTHON_INSTALL_DIR="$PWD/.runtime/python"
exec uv run --no-config --no-project --python 3.12 python -Xutf8 -B setup.py --uv "$@"
