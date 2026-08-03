#!/bin/zsh

cd -- "${0:A:h}" || exit 1

setup_python=""
if command -v python3 >/dev/null 2>&1; then
  setup_python="$(command -v python3)"
elif command -v python >/dev/null 2>&1; then
  setup_python="$(command -v python)"
fi

if [[ -z "$setup_python" ]]; then
  setup_python_candidates=(
    "${0:A:h}/../../.venv/bin/python"
    "${0:A:h}/../../../standalone-env/bin/python"
    "$HOME/ComfyUI/.venv/bin/python"
    "$HOME/Applications/ComfyUI/.venv/bin/python"
    "$HOME"/ComfyUI-Installs/*/ComfyUI/.venv/bin/python(N)
    "$HOME"/Documents/ComfyUI-Installs/*/ComfyUI/.venv/bin/python(N)
  )
  for candidate in "${setup_python_candidates[@]}"; do
    if [[ -x "$candidate" ]]; then
      setup_python="$candidate"
      break
    fi
  done
fi

if [[ -n "$setup_python" ]]; then
  "$setup_python" scripts/quick_setup.py --skip-key
  setup_status=$?
else
  echo "Python 3 was not found automatically. See the Terminal fallback in README.md."
  setup_status=1
fi

echo
read -r "?Press Return to close this window."
exit "$setup_status"
