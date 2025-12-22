#!/usr/bin/env python3
"""
TTS Microservice using Chatterbox
Runs on port 3002 with its own compatible environment
"""

import io
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
import uvicorn
import torch
import numpy as np
from scipy.io import wavfile

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# Global model reference
tts_model = None

app = FastAPI(title="TTS Microservice (Chatterbox)")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup_event():
    global tts_model
    print("=" * 50)
    print("[*] Loading Chatterbox TTS model...")
    print("=" * 50)
    
    from chatterbox.tts import ChatterboxTTS
    # Use cuda:0 since CUDA_VISIBLE_DEVICES=1 remaps GPU 1 to index 0
    tts_model = ChatterboxTTS.from_pretrained(device="cuda:0")
    
    print("[*] Chatterbox TTS loaded!")
    print(f"[*] Sample rate: {tts_model.sr}")
    print("=" * 50)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "model": "ResembleAI/chatterbox",
        "gpu_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "N/A",
        "gpu_memory_allocated": f"{torch.cuda.memory_allocated()/1e9:.2f} GB",
    }


class TTSRequest(BaseModel):
    text: str
    voice: str = "default"


def split_into_sentences(text):
    """Split text into sentences for more reliable TTS generation."""
    import re
    # Split on sentence boundaries (. ! ?) but keep the punctuation
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    # Filter out empty strings and strip whitespace
    return [s.strip() for s in sentences if s.strip()]


@app.post("/tts")
async def synthesize(request: TTSRequest):
    import time

    start_time = time.time()
    logger.info("=" * 50)
    logger.info("[TTS] Received synthesis request")
    logger.info("[TTS] Text: \"%s\"", request.text[:100] + "..." if len(request.text) > 100 else request.text)
    logger.info("[TTS] Full text length: %d characters", len(request.text))

    try:
        # Split text into sentences for more reliable generation
        sentences = split_into_sentences(request.text)
        logger.info("[TTS] Split into %d sentences", len(sentences))

        all_audio = []

        for i, sentence in enumerate(sentences):
            if not sentence:
                continue
            logger.info("[TTS] Generating sentence %d/%d: \"%s\"", i+1, len(sentences),
                       sentence[:50] + "..." if len(sentence) > 50 else sentence)

            wav = tts_model.generate(sentence)
            wav_np = wav.squeeze().cpu().numpy()
            all_audio.append(wav_np)

            # Add a small pause between sentences (0.2 seconds of silence)
            if i < len(sentences) - 1:
                pause = np.zeros(int(tts_model.sr * 0.2))
                all_audio.append(pause)

        # Concatenate all audio
        if all_audio:
            combined_audio = np.concatenate(all_audio)
        else:
            combined_audio = np.zeros(int(tts_model.sr * 0.1))  # Return short silence if no audio

        wav_int16 = (combined_audio * 32767).astype(np.int16)

        buffer = io.BytesIO()
        wavfile.write(buffer, tts_model.sr, wav_int16)
        buffer.seek(0)

        elapsed = time.time() - start_time
        audio_duration = len(combined_audio) / tts_model.sr
        logger.info("[TTS] Audio generated: %.2f seconds", audio_duration)
        logger.info("[TTS] Processing time: %.2f seconds", elapsed)
        logger.info("=" * 50)

        # Clear CUDA cache to prevent memory fragmentation
        torch.cuda.empty_cache()

        return StreamingResponse(buffer, media_type="audio/wav")
    except Exception as e:
        import traceback
        traceback.print_exc()
        logger.error("[TTS] Error: %s", str(e))
        # Clear cache even on error
        torch.cuda.empty_cache()
        return JSONResponse({"error": str(e)}, status_code=500)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=3003,
        ssl_keyfile="/home/ubuntu/qwen/chatbot-ui/certs/key.pem",
        ssl_certfile="/home/ubuntu/qwen/chatbot-ui/certs/cert.pem"
    )
