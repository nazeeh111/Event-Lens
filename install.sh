#!/bin/sh
# Run once from an extracted source release. Everything except the project
# and model store lives next to this script.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
install="$PWD/.runtime"
mkdir -p "$install"
export UV_CACHE_DIR="$install/cache" UV_PYTHON_INSTALL_DIR="$install/python"
uv="$install/uv"
if [ "${EVENT_LENS_MANAGED:-0}" != 1 ] && command -v uv >/dev/null 2>&1; then
  uv="$(command -v uv)"
elif [ ! -x "$uv" ]; then
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) arch=aarch64-apple-darwin; hash=dc3bee4abbb3bac267a3985a23ea7617d19d41ff381dbaf560ba415ad65af68f ;;
    Darwin-x86_64) arch=x86_64-apple-darwin; hash=f86836c637333c65bbc7902acc9c49888eef9fbd15dccbc1946b10e30b041073 ;;
    Linux-x86_64) arch=x86_64-unknown-linux-gnu; hash=c2def3db178ade63933fa15ffc96e882c196ce53e06173dcee05b36c5f6f68f5 ;;
    Linux-aarch64) arch=aarch64-unknown-linux-gnu; hash=f8e23ec786b18660ade6b033b6191b7e9c283c872eeb8c4531d56a873decf160 ;;
    *) echo 'Install uv for your platform and retry.' >&2; exit 1 ;;
  esac
  url="https://github.com/astral-sh/uv/releases/download/0.9.18/uv-$arch.tar.gz"
  curl -fLsS --retry 3 "$url" -o "$install/uv.tar.gz"
  if command -v sha256sum >/dev/null; then
    got=$(sha256sum "$install/uv.tar.gz" | cut -d ' ' -f 1)
  else
    got=$(shasum -a 256 "$install/uv.tar.gz" | cut -d ' ' -f 1)
  fi
  [ "$got" = "$hash" ] || { echo 'uv archive checksum mismatch' >&2; exit 1; }
  tar -xzf "$install/uv.tar.gz" -C "$install" --strip-components=1 "uv-$arch/uv"
fi
venv="$install/app"
if [ "${EVENT_LENS_MANAGED:-0}" = 1 ]; then export UV_MANAGED_PYTHON=1; fi
if [ ! -x "$venv/bin/python" ]; then "$uv" venv --python 3.12 "$venv"; fi
py="$venv/bin/python"
"$uv" pip install --python "$py" .
if [ "$(uname -s)" = Linux ]; then
  "$uv" pip install --python "$py" 'pywebview[qt]>=5.4' || echo 'Using your default browser instead.'
else
  "$uv" pip install --python "$py" 'pywebview>=5.4' || echo 'Using your default browser instead.'
fi
if [ "$#" = 0 ] || [ "$1" != "--signal" ]; then
  if "$uv" pip install --python "$py" '.[models]'; then
    "$py" -m eventlens setup || echo 'Some models are unavailable. Retry in Project & models.'
  else
    echo 'Signal mode only. Rerun install.sh to retry installing model libraries.' >&2
  fi
fi
"$py" -m eventlens doctor
echo 'Open Event Lens.command or run sh "Event Lens.command" to start offline.'
