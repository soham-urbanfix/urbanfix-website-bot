#!/usr/bin/env bash
# Build a Lambda deployment zip with Linux-compatible dependencies.
# Run via Docker so the wheels match the Lambda runtime (linux x86_64):
#   docker run --rm -v "$PWD:/work" -w /work python:3.13-slim bash scripts/build_lambda_zip.sh
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf build/package build/urban-assist-lambda.zip
python -m pip install --no-cache-dir -t build/package -r requirements.txt
cp -r api *.py build/package/

python - <<'PY'
import shutil
shutil.make_archive('build/urban-assist-lambda', 'zip', 'build/package')
print('zip created: build/urban-assist-lambda.zip')
PY
