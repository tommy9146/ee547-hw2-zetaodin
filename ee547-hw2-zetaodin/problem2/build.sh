#!/bin/bash
set -euo pipefail
echo "Building autoencoder training container..."
docker build -t arxiv-embeddings:latest .
echo "Build complete"