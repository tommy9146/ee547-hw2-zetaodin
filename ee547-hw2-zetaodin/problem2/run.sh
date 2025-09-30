#!/bin/bash
set -euo pipefail

if [ $# -lt 2 ]; then
    echo "Usage: $0 <input_papers.json> <output_dir> [epochs] [batch_size]" >&2
    echo "Example: $0 ../problem1/sample_data/papers.json output/ 50 32" >&2
    exit 1
fi

INPUT_FILE="$1"
OUTPUT_DIR="$2"
EPOCHS="${3:-50}"
BATCH_SIZE="${4:-32}"

abspath() { python3 - "$1" <<'PY'
import os,sys
print(os.path.abspath(sys.argv[1]))
PY
}

INPUT_ABS="$(abspath "$INPUT_FILE")"
OUTPUT_ABS="$(abspath "$OUTPUT_DIR")"

if [ ! -f "$INPUT_ABS" ]; then
    echo "Error: Input file $INPUT_ABS not found" >&2
    exit 1
fi

mkdir -p "$OUTPUT_ABS"

echo "Training embeddings with the following settings:"
echo "  Input: $INPUT_ABS"
echo "  Output: $OUTPUT_ABS"
echo "  Epochs: $EPOCHS"
echo "  Batch size: $BATCH_SIZE"
echo ""

docker run --rm \
    --name arxiv-embeddings \
    -v "$INPUT_ABS":/data/input/papers.json:ro \
    -v "$OUTPUT_ABS":/data/output \
    arxiv-embeddings:latest \
    /data/input/papers.json /data/output --epochs "$EPOCHS" --batch_size "$BATCH_SIZE"