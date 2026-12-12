#!/bin/bash
# P-000 raw inference benchmark (llama-bench). Bounded: short outputs, one repetition per size.
# Usage: experiments/p000/bench.sh <outdir>
set -euo pipefail
RT="$HOME/prometheus-runtime"
BIN="$RT/llama.cpp/llama-b13083"
MODEL="$RT/models/P-000/Qwen3.5-4B-Q4_K_M.gguf"
OUT="${1:?outdir}"
mkdir -p "$OUT"
# 1. thread count: 4 physical vs 8 logical cores, short prompt and generation
/usr/bin/time -l "$BIN/llama-bench" -m "$MODEL" -t 4,8 -p 512 -n 64 -r 2 -o json >"$OUT/threads.json" 2>"$OUT/threads.err"
# 2. prompt processing at the context sizes PROMETHEUS needs (no generation)
/usr/bin/time -l "$BIN/llama-bench" -m "$MODEL" -t "${THREADS:-4}" -p 2048,4096,8192,16384 -n 0 -r 1 -o json \
  >"$OUT/pp.json" 2>"$OUT/pp.err"
# 3. generation speed at increasing context depth (64 new tokens after N tokens of context)
/usr/bin/time -l "$BIN/llama-bench" -m "$MODEL" -t "${THREADS:-4}" -p 0 -n 64 -d 0,4096,16384 -r 1 -o json \
  >"$OUT/tg_depth.json" 2>"$OUT/tg_depth.err"
