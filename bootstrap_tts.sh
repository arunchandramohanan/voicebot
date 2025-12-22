#!/bin/bash

# Bootstrap script for TTS microservice (Chatterbox)
# Runs on port 3002

cd /home/ubuntu/qwen

# Kill any existing TTS server
pkill -f tts_server.py 2>/dev/null
sleep 2

echo "Starting TTS microservice (Chatterbox)..."
echo "================================================"

# Run TTS server with its own environment
/home/ubuntu/qwen/tts_env/bin/python3 /home/ubuntu/qwen/tts_server.py
