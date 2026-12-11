#!/bin/sh
# Run the MCP server (--serve) or its client from any project directory.
set -eu
scripts_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
runtime_dir=${VF_LOCAL_PRODUCTION_RUNTIME:-"${XDG_DATA_HOME:-$HOME/.local/share}/verdantflare/local-production"}
if [ ! -x "$runtime_dir/bin/python" ]; then
    echo "Install a Python 3.11+ virtual environment at $runtime_dir and use local-production-requirements.txt." >&2
    exit 1
fi
entry=local_production_client.py
if [ "${1:-}" = "--serve" ]; then
    shift
    entry=local_production.py
fi
PATH="$runtime_dir/bin:$PATH" exec "$runtime_dir/bin/python" "$scripts_dir/$entry" "$@"
