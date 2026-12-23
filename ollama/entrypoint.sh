#!/bin/sh
set -eu

ollama serve &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

until ollama list >/dev/null 2>&1; do
    kill -0 "$server" || exit 1
    sleep 1
done

model=${BASE_MODEL:-$OLLAMA_MODEL}
if ! ollama show "$model" >/dev/null 2>&1; then
    ollama pull "$model"
fi
if [ -n "${BASE_MODEL:-}" ]; then
    {
        printf 'FROM %s\n' "$BASE_MODEL"
        cat /opt/router/bielik-router.modelfile
    } > /tmp/Modelfile
    ollama create "$OLLAMA_MODEL" -f /tmp/Modelfile
fi
touch /tmp/model-ready
wait "$server"
