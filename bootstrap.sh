#!/bin/bash

# Bootstrap script for unified voice bot server
# - Unified server on port 3001 (LLM + ASR + WebSocket)
# - TTS microservice on port 3003

cd /home/ubuntu/qwen

# Kill any existing servers
pkill -f unified_server.py 2>/dev/null
pkill -f tts_server.py 2>/dev/null
sleep 2

echo "================================================"
echo "Starting TTS microservice (Chatterbox) on port 3003..."
echo "================================================"

# Start TTS microservice in background (GPU 1)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True CUDA_VISIBLE_DEVICES=1 /home/ubuntu/qwen/tts_env/bin/python3 /home/ubuntu/qwen/tts_server.py > /tmp/tts_server.log 2>&1 &
TTS_PID=$!
echo "TTS microservice started (PID: $TTS_PID)"

# Wait for TTS to be ready
echo "Waiting for TTS microservice to start..."
sleep 15

echo ""
echo "================================================"
echo "Starting unified server (LLM + ASR) on port 3001..."
echo "================================================"

# Run main server (foreground, GPU 0)
# VLLM_USE_V1=0 forces legacy engine to avoid multiprocess bugs in vLLM 0.12
VLLM_USE_V1=0 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True CUDA_VISIBLE_DEVICES=0 /home/ubuntu/qwen/vllm_env/bin/python3 /home/ubuntu/qwen/unified_server.py
