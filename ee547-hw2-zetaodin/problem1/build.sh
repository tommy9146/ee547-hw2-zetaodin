#!/bin/bash
set -euo pipefail
docker build -t arxiv-server:latest .
echo "Build complete."