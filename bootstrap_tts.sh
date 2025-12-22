#!/bin/bash

# Bootstrap script for TTS microservice (Chatterbox)
# Runs on port 3003

set -e
cd /home/ubuntu/qwen

echo "================================================"
echo "Checking and installing dependencies..."
echo "================================================"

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

# ============ Kill Existing Server ============
pkill -f tts_server.py 2>/dev/null || true
sleep 2

echo "================================================"
echo "Starting TTS microservice (Chatterbox) on port 3003..."
echo "================================================"

# Run TTS server with its own environment
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/ubuntu/qwen/tts_env/bin/python3 /home/ubuntu/qwen/tts_server.py
