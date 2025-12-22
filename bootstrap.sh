#!/bin/bash

# Bootstrap script for unified voice bot server
# - Unified server on port 3001 (LLM + ASR + WebSocket)
# - TTS microservice on port 3003

set -e
cd /home/ubuntu/qwen

echo "================================================"
echo "Checking and installing dependencies..."
echo "================================================"

# ============ vLLM Environment Setup ============
if [ ! -d "/home/ubuntu/qwen/vllm_env" ]; then
    echo "[*] Creating vllm_env virtual environment..."
    python3 -m venv /home/ubuntu/qwen/vllm_env
fi

# Check if vllm is installed
if ! /home/ubuntu/qwen/vllm_env/bin/python3 -c "import vllm" 2>/dev/null; then
    echo "[*] Installing vLLM environment dependencies..."
    /home/ubuntu/qwen/vllm_env/bin/pip install --upgrade pip
    /home/ubuntu/qwen/vllm_env/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
    /home/ubuntu/qwen/vllm_env/bin/pip install vllm transformers accelerate
    /home/ubuntu/qwen/vllm_env/bin/pip install uvicorn fastapi pydantic httpx
    /home/ubuntu/qwen/vllm_env/bin/pip install scipy soundfile numpy
fi

# ============ Clone Chatterbox if not present ============
if [ ! -d "/home/ubuntu/qwen/chatterbox" ]; then
    echo "[*] Cloning Chatterbox repository..."
    git clone https://github.com/resemble-ai/chatterbox.git /home/ubuntu/qwen/chatterbox
    echo "[*] Chatterbox cloned!"
fi

# ============ TTS Environment Setup ============
if [ ! -d "/home/ubuntu/qwen/tts_env" ]; then
    echo "[*] Creating tts_env virtual environment..."
    python3 -m venv /home/ubuntu/qwen/tts_env
fi

# Check if chatterbox is installed
if ! /home/ubuntu/qwen/tts_env/bin/python3 -c "from chatterbox.tts import ChatterboxTTS" 2>/dev/null; then
    echo "[*] Installing TTS environment dependencies..."
    /home/ubuntu/qwen/tts_env/bin/pip install --upgrade pip
    /home/ubuntu/qwen/tts_env/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
    /home/ubuntu/qwen/tts_env/bin/pip install -e /home/ubuntu/qwen/chatterbox
    /home/ubuntu/qwen/tts_env/bin/pip install uvicorn fastapi pydantic scipy
fi

# ============ Model Downloads ============
# Download Qwen3-8B-AWQ if not present
if [ ! -d "/home/ubuntu/qwen/Qwen3-8B-AWQ" ] || [ ! -f "/home/ubuntu/qwen/Qwen3-8B-AWQ/config.json" ]; then
    echo "[*] Downloading Qwen3-8B-AWQ model..."
    /home/ubuntu/qwen/vllm_env/bin/pip install huggingface_hub
    /home/ubuntu/qwen/vllm_env/bin/python3 -c "
from huggingface_hub import snapshot_download
snapshot_download(repo_id='Qwen/Qwen3-8B-AWQ', local_dir='/home/ubuntu/qwen/Qwen3-8B-AWQ')
"
    echo "[*] Qwen3-8B-AWQ downloaded!"
fi

# Download GLM-ASR-Nano if not present
if [ ! -d "/home/ubuntu/qwen/asrnano/GLM-ASR-Nano-2512" ] || [ ! -f "/home/ubuntu/qwen/asrnano/GLM-ASR-Nano-2512/config.json" ]; then
    echo "[*] Downloading GLM-ASR-Nano-2512 model..."
    mkdir -p /home/ubuntu/qwen/asrnano
    /home/ubuntu/qwen/vllm_env/bin/pip install huggingface_hub
    /home/ubuntu/qwen/vllm_env/bin/python3 -c "
from huggingface_hub import snapshot_download
snapshot_download(repo_id='THUDM/GLM-ASR-Nano-2512', local_dir='/home/ubuntu/qwen/asrnano/GLM-ASR-Nano-2512')
"
    echo "[*] GLM-ASR-Nano-2512 downloaded!"
fi

# ============ SSL Certificates ============
if [ ! -f "/home/ubuntu/qwen/chatbot-ui/certs/cert.pem" ]; then
    echo "[*] Generating SSL certificates..."
    mkdir -p /home/ubuntu/qwen/chatbot-ui/certs
    openssl req -x509 -newkey rsa:4096 -keyout /home/ubuntu/qwen/chatbot-ui/certs/key.pem \
        -out /home/ubuntu/qwen/chatbot-ui/certs/cert.pem -days 365 -nodes \
        -subj "/CN=localhost"
    echo "[*] SSL certificates generated!"
fi

echo "[*] All dependencies ready!"
echo ""

# ============ Kill Existing Servers ============
pkill -f unified_server.py 2>/dev/null || true
pkill -f tts_server.py 2>/dev/null || true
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
