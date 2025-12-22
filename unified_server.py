#!/usr/bin/env python3
"""
Unified server combining LLM (vLLM), ASR (GLM-ASR-Nano), and TTS (CosyVoice)
"""

import os
# Force vLLM to use legacy V0 engine to avoid multiprocess bugs
os.environ["VLLM_USE_V1"] = "0"

import sys
import signal
import tempfile
import io
import logging
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# TTS microservice URL
TTS_SERVICE_URL = "https://localhost:3003"

import torch
import numpy as np
from scipy.io import wavfile
import soundfile as sf

import uvicorn
from fastapi import FastAPI, UploadFile, File, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
from typing import List, Optional, Dict, Set
import asyncio
import json
import re
import httpx

# Model paths
LLM_MODEL_PATH = "/home/ubuntu/qwen/Qwen3-8B-AWQ"
ASR_MODEL_PATH = "/home/ubuntu/qwen/asrnano/GLM-ASR-Nano-2512"
TTS_MODEL_PATH = "ResembleAI/chatterbox"

# Configuration
GPU_MEMORY_UTILIZATION = 0.50  # GPU 0 for LLM/ASR, TTS runs on GPU 1
MAX_MODEL_LEN = 4096
HOST = "0.0.0.0"
PORT = 3001

# Global model references
llm = None  # Synchronous vLLM LLM
asr_model = None
asr_tokenizer = None
asr_feature_extractor = None
asr_config = None
tts_model = None


# ============ WebSocket Support Classes ============
class SentenceBuffer:
    """Accumulates LLM tokens and detects sentence boundaries."""

    SENTENCE_ENDINGS = {'.', '!', '?'}
    ABBREVIATIONS = {'mr.', 'mrs.', 'ms.', 'dr.', 'prof.', 'etc.', 'e.g.', 'i.e.', 'vs.', 'inc.', 'ltd.', 'jr.', 'sr.'}

    def __init__(self):
        self.buffer = ""
        self.sentence_index = 0

    def add_token(self, token: str) -> Optional[str]:
        """Add token to buffer, return complete sentence if detected, None otherwise."""
        self.buffer += token

        # Check for sentence boundary
        stripped = self.buffer.rstrip()
        if stripped and stripped[-1] in self.SENTENCE_ENDINGS:
            # Check it's not an abbreviation
            lower_buffer = stripped.lower()
            is_abbreviation = any(lower_buffer.endswith(abbr) for abbr in self.ABBREVIATIONS)

            if not is_abbreviation and len(stripped) > 1:
                sentence = stripped
                self.buffer = ""
                self.sentence_index += 1
                return sentence

        return None

    def flush(self) -> Optional[str]:
        """Return any remaining content in buffer."""
        if self.buffer.strip():
            sentence = self.buffer.strip()
            self.buffer = ""
            self.sentence_index += 1
            return sentence
        return None

    def reset(self):
        """Reset the buffer state."""
        self.buffer = ""
        self.sentence_index = 0


class ConnectionManager:
    """Manages WebSocket connections."""

    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.connection_states: Dict[str, dict] = {}

    async def connect(self, websocket: WebSocket, client_id: str):
        await websocket.accept()
        self.active_connections[client_id] = websocket
        self.connection_states[client_id] = {
            "conversation": [],
            "is_generating": False,
            "cancel_generation": False,
        }
        logger.info(f"[WS] Client {client_id} connected")

    def disconnect(self, client_id: str):
        if client_id in self.active_connections:
            del self.active_connections[client_id]
        if client_id in self.connection_states:
            del self.connection_states[client_id]
        logger.info(f"[WS] Client {client_id} disconnected")

    async def send_json(self, client_id: str, data: dict):
        if client_id in self.active_connections:
            try:
                await self.active_connections[client_id].send_json(data)
            except Exception as e:
                logger.error(f"[WS] Error sending to {client_id}: {e}")

    async def send_bytes(self, client_id: str, data: bytes):
        if client_id in self.active_connections:
            try:
                await self.active_connections[client_id].send_bytes(data)
            except Exception as e:
                logger.error(f"[WS] Error sending bytes to {client_id}: {e}")

    def get_state(self, client_id: str) -> Optional[dict]:
        return self.connection_states.get(client_id)

    def cancel_generation(self, client_id: str):
        if client_id in self.connection_states:
            self.connection_states[client_id]["cancel_generation"] = True


ws_manager = ConnectionManager()

app = FastAPI(title="Unified Voice Bot Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def cleanup():
    global llm, asr_model, tts_model
    print("[*] Cleaning up resources...")
    if llm:
        del llm
    if asr_model:
        del asr_model
    if tts_model:
        del tts_model
    torch.cuda.empty_cache()
    print("[*] Cleanup complete")

def signal_handler(sig, frame):
    print(f"\n[!] Received signal {sig}, shutting down...")
    cleanup()
    sys.exit(0)

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


@app.on_event("startup")
async def startup_event():
    global llm, asr_model, asr_tokenizer, asr_feature_extractor, asr_config, tts_model

    print("=" * 50)
    print("[*] Loading models...")
    print("=" * 50)

    # Load LLM (synchronous, will use asyncio.to_thread for async calls)
    print("[*] Loading LLM (Qwen3-8B with vLLM)...")
    from vllm import LLM
    llm = LLM(
        model=LLM_MODEL_PATH,
        trust_remote_code=True,
        gpu_memory_utilization=GPU_MEMORY_UTILIZATION,
        max_model_len=MAX_MODEL_LEN,
        enforce_eager=True,
    )
    print("[*] LLM loaded!")

    # Load ASR
    print("[*] Loading ASR model (GLM-ASR-Nano)...")
    from transformers import AutoModelForCausalLM, AutoTokenizer, AutoConfig, WhisperFeatureExtractor
    asr_config = AutoConfig.from_pretrained(ASR_MODEL_PATH, trust_remote_code=True)
    asr_tokenizer = AutoTokenizer.from_pretrained(ASR_MODEL_PATH, trust_remote_code=True)
    asr_feature_extractor = WhisperFeatureExtractor(
        feature_size=128, sampling_rate=16000, hop_length=160,
        n_fft=400, padding_value=0.0
    )
    asr_model = AutoModelForCausalLM.from_pretrained(
        ASR_MODEL_PATH,
        config=asr_config,
        torch_dtype=torch.bfloat16,
        trust_remote_code=True,
    ).to("cuda")
    asr_model.eval()
    print("[*] ASR model loaded!")

    # TTS runs as separate microservice on port 3002
    print("[*] TTS: Using Chatterbox microservice on port 3002")

    print("=" * 50)
    print("[*] All models loaded! Server ready.")
    print("=" * 50)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "llm_model": LLM_MODEL_PATH,
        "asr_model": ASR_MODEL_PATH,
        "tts_model": TTS_MODEL_PATH,
        "gpu_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "N/A",
        "gpu_memory_allocated": f"{torch.cuda.memory_allocated()/1e9:.2f} GB",
        "gpu_memory_reserved": f"{torch.cuda.memory_reserved()/1e9:.2f} GB",
    }


@app.get("/voices")
async def get_voices():
    return {"voices": ["default", "english", "chinese"]}


# ============ LLM Endpoints ============
class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[Message]
    max_tokens: int = 2048
    temperature: float = 0.7
    stream: bool = False
    enable_thinking: bool = False


@app.post("/v1/chat")
async def chat(request: ChatRequest):
    from vllm import SamplingParams
    import json
    import time

    start_time = time.time()
    logger.info("=" * 50)
    logger.info("[LLM] Received chat request")

    # Get last user message for logging
    last_user_msg = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
    logger.info("[LLM] User input: \"%s\"", last_user_msg[:100] + "..." if len(last_user_msg) > 100 else last_user_msg)

    # Build prompt with TTS-friendly system instruction
    tts_instruction = """You are a helpful voice assistant. Your responses will be read aloud by a text-to-speech system.

CRITICAL RULES:
1. Write ONLY in complete, grammatically correct sentences that flow naturally when spoken aloud.
2. NEVER use bullet points, numbered lists, dashes, or any list formatting.
3. NEVER use markdown like ** or ## or any special formatting.
4. NEVER use colons followed by lists.
5. Instead of listing items, weave them into natural flowing paragraphs.
6. Keep responses concise - 2-4 sentences maximum.
7. Do NOT use emojis or special characters.

Respond conversationally as if speaking to someone."""

    prompt = f"<|im_start|>system\n{tts_instruction}<|im_end|>\n"

    for i, msg in enumerate(request.messages):
        if msg.role == "system":
            prompt += f"<|im_start|>system\n{msg.content}<|im_end|>\n"
        elif msg.role == "user":
            content = msg.content
            if not request.enable_thinking and i == len(request.messages) - 1:
                content = content + " /no_think"
            prompt += f"<|im_start|>user\n{content}<|im_end|>\n"
        elif msg.role == "assistant":
            prompt += f"<|im_start|>assistant\n{msg.content}<|im_end|>\n"

    if request.enable_thinking:
        prompt += "<|im_start|>assistant\n<think>\n"
    else:
        prompt += "<|im_start|>assistant\n"

    sampling_params = SamplingParams(
        temperature=request.temperature,
        max_tokens=request.max_tokens,
        stop=["<|im_end|>", "<|endoftext|>"],
    )

    # Run LLM in thread pool to not block async event loop
    def generate():
        return llm.generate([prompt], sampling_params)

    outputs = await asyncio.to_thread(generate)
    generated_text = outputs[0].outputs[0].text

    thinking = None
    content = generated_text

    if "</think>" in generated_text:
        parts = generated_text.split("</think>")
        if request.enable_thinking:
            thinking = parts[0].strip()
        content = parts[1].strip() if len(parts) > 1 else parts[0].strip()

    content = content.replace("<think>", "").replace("</think>", "").strip()

    elapsed = time.time() - start_time
    logger.info("[LLM] Response: \"%s\"", content[:150] + "..." if len(content) > 150 else content)
    logger.info("[LLM] Processing time: %.2f seconds", elapsed)
    logger.info("=" * 50)

    torch.cuda.empty_cache()

    if request.stream:
        async def generate_sse():
            if thinking:
                yield f"data: {json.dumps({'type': 'thinking', 'content': thinking})}\n\n"
            yield f"data: {json.dumps({'type': 'content', 'content': content})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return StreamingResponse(generate_sse(), media_type="text/event-stream")

    return {"content": content, "thinking": thinking}


# ============ ASR Endpoints ============
def get_audio_token_length(seconds, merge_factor=2):
    frames_per_second = 100
    num_frames = int(seconds * frames_per_second)
    return (num_frames + merge_factor - 1) // merge_factor


@app.post("/asr")
async def transcribe(audio: UploadFile = File(...)):
    import torchaudio
    import time

    start_time = time.time()
    logger.info("=" * 50)
    logger.info("[ASR] Received audio file: %s", audio.filename)

    tmp_path = tempfile.mktemp(suffix=".wav")
    try:
        content = await audio.read()
        logger.info("[ASR] Audio size: %.2f KB", len(content) / 1024)

        if audio.filename and audio.filename.endswith('.webm'):
            import subprocess
            webm_path = tempfile.mktemp(suffix=".webm")
            with open(webm_path, 'wb') as f:
                f.write(content)
            subprocess.run(['ffmpeg', '-y', '-i', webm_path, '-ar', '16000', '-ac', '1', tmp_path],
                          capture_output=True, check=True)
            os.unlink(webm_path)
        else:
            with open(tmp_path, 'wb') as f:
                f.write(content)

        wav_np, sr = sf.read(tmp_path)
        if len(wav_np.shape) > 1:
            wav_np = wav_np[:, 0]
        wav = torch.from_numpy(wav_np).unsqueeze(0).float()

        if sr != asr_feature_extractor.sampling_rate:
            wav = torchaudio.transforms.Resample(sr, asr_feature_extractor.sampling_rate)(wav)

        tokens = []
        tokens += asr_tokenizer.encode("<|user|>")
        tokens += asr_tokenizer.encode("\n")

        audios = []
        audio_offsets = []
        audio_length = []
        chunk_size = 30 * asr_feature_extractor.sampling_rate

        for start in range(0, wav.shape[1], chunk_size):
            chunk = wav[:, start: start + chunk_size]
            mel = asr_feature_extractor(
                chunk.numpy(),
                sampling_rate=asr_feature_extractor.sampling_rate,
                return_tensors="pt",
                padding="max_length",
            )["input_features"]
            audios.append(mel)
            seconds = chunk.shape[1] / asr_feature_extractor.sampling_rate
            num_tokens = get_audio_token_length(seconds, asr_config.merge_factor)
            tokens += asr_tokenizer.encode("<|begin_of_audio|>")
            audio_offsets.append(len(tokens))
            tokens += [0] * num_tokens
            tokens += asr_tokenizer.encode("<|end_of_audio|>")
            audio_length.append(num_tokens)

        tokens += asr_tokenizer.encode("<|user|>")
        tokens += asr_tokenizer.encode("\nPlease transcribe this audio into text")
        tokens += asr_tokenizer.encode("<|assistant|>")
        tokens += asr_tokenizer.encode("\n")

        input_ids = torch.tensor([tokens], device="cuda")
        attention_mask = torch.ones(1, len(tokens), dtype=torch.long, device="cuda")
        audios = torch.cat(audios, dim=0).to(device="cuda", dtype=torch.bfloat16)

        with torch.no_grad():
            output_ids = asr_model.generate(
                inputs=input_ids,
                attention_mask=attention_mask,
                audios=audios,
                audio_offsets=[audio_offsets],
                audio_length=[audio_length],
                max_new_tokens=500,
                do_sample=False,
            )

        response = asr_tokenizer.decode(output_ids[0][len(input_ids[0]):], skip_special_tokens=True)
        transcribed_text = response.strip()

        elapsed = time.time() - start_time
        logger.info("[ASR] Transcribed text: \"%s\"", transcribed_text)
        logger.info("[ASR] Processing time: %.2f seconds", elapsed)
        logger.info("=" * 50)

        # Clear CUDA cache after ASR inference to prevent memory fragmentation
        torch.cuda.empty_cache()

        return {"text": transcribed_text}

    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ============ TTS Endpoints ============
class TTSRequest(BaseModel):
    text: str
    voice: str = "default"


@app.post("/tts")
async def synthesize(request: TTSRequest):
    import time
    import httpx

    start_time = time.time()
    logger.info("=" * 50)
    logger.info("[TTS] Received synthesis request")
    logger.info("[TTS] Text to synthesize: \"%s\"", request.text[:100] + "..." if len(request.text) > 100 else request.text)

    try:
        # Proxy to TTS microservice
        async with httpx.AsyncClient(verify=False, timeout=120.0) as client:
            response = await client.post(
                f"{TTS_SERVICE_URL}/tts",
                json={"text": request.text, "voice": request.voice}
            )

            if response.status_code != 200:
                logger.error("[TTS] Microservice error: %s", response.text)
                return JSONResponse({"error": response.text}, status_code=response.status_code)

            elapsed = time.time() - start_time
            logger.info("[TTS] Audio received from microservice")
            logger.info("[TTS] Total time: %.2f seconds", elapsed)
            logger.info("=" * 50)

            return StreamingResponse(
                io.BytesIO(response.content),
                media_type="audio/wav"
            )
    except Exception as e:
        import traceback
        traceback.print_exc()
        logger.error("[TTS] Error: %s", str(e))
        return JSONResponse({"error": str(e)}, status_code=500)


# ============ WebSocket Conversation Endpoint ============
async def process_asr_from_bytes(audio_bytes: bytes) -> str:
    """Process raw PCM16 audio bytes through ASR."""
    import torchaudio

    # Convert PCM16 bytes to numpy array
    pcm16 = np.frombuffer(audio_bytes, dtype=np.int16)
    wav_np = pcm16.astype(np.float32) / 32768.0

    # Ensure minimum length
    if len(wav_np) < 1600:  # Less than 0.1 seconds
        return ""

    wav = torch.from_numpy(wav_np).unsqueeze(0).float()

    # Resample if needed (assuming 16kHz input)
    if asr_feature_extractor.sampling_rate != 16000:
        wav = torchaudio.transforms.Resample(16000, asr_feature_extractor.sampling_rate)(wav)

    tokens = []
    tokens += asr_tokenizer.encode("<|user|>")
    tokens += asr_tokenizer.encode("\n")

    audios = []
    audio_offsets = []
    audio_length = []
    chunk_size = 30 * asr_feature_extractor.sampling_rate

    for start in range(0, wav.shape[1], chunk_size):
        chunk = wav[:, start: start + chunk_size]
        mel = asr_feature_extractor(
            chunk.numpy(),
            sampling_rate=asr_feature_extractor.sampling_rate,
            return_tensors="pt",
            padding="max_length",
        )["input_features"]
        audios.append(mel)
        seconds = chunk.shape[1] / asr_feature_extractor.sampling_rate
        num_tokens = get_audio_token_length(seconds, asr_config.merge_factor)
        tokens += asr_tokenizer.encode("<|begin_of_audio|>")
        audio_offsets.append(len(tokens))
        tokens += [0] * num_tokens
        tokens += asr_tokenizer.encode("<|end_of_audio|>")
        audio_length.append(num_tokens)

    tokens += asr_tokenizer.encode("<|user|>")
    tokens += asr_tokenizer.encode("\nPlease transcribe this audio into text")
    tokens += asr_tokenizer.encode("<|assistant|>")
    tokens += asr_tokenizer.encode("\n")

    input_ids = torch.tensor([tokens], device="cuda")
    attention_mask = torch.ones(1, len(tokens), dtype=torch.long, device="cuda")
    audios_tensor = torch.cat(audios, dim=0).to(device="cuda", dtype=torch.bfloat16)

    with torch.no_grad():
        output_ids = asr_model.generate(
            inputs=input_ids,
            attention_mask=attention_mask,
            audios=audios_tensor,
            audio_offsets=[audio_offsets],
            audio_length=[audio_length],
            max_new_tokens=500,
            do_sample=False,
        )

    response = asr_tokenizer.decode(output_ids[0][len(input_ids[0]):], skip_special_tokens=True)
    torch.cuda.empty_cache()

    return response.strip()


async def generate_tts_for_sentence(sentence: str, sentence_index: int):
    """Generate TTS for a sentence and return audio data (no streaming)."""
    logger.info("[WS-TTS] Generating sentence %d: %s", sentence_index + 1, sentence[:50])

    try:
        async with httpx.AsyncClient(verify=False, timeout=60.0) as http_client:
            response = await http_client.post(
                f"{TTS_SERVICE_URL}/tts",
                json={"text": sentence, "voice": "default"}
            )

            if response.status_code == 200:
                return {"index": sentence_index, "audio": response.content}

    except Exception as e:
        logger.error("[WS-TTS] Error for sentence %d: %s", sentence_index, str(e))

    return {"index": sentence_index, "audio": None}


async def send_audio_to_client(client_id: str, audio_data: bytes, sentence_index: int, total_sentences: int):
    """Send audio data to client in chunks (must be called sequentially)."""
    state = ws_manager.get_state(client_id)
    if not state or state["cancel_generation"]:
        return

    await ws_manager.send_json(client_id, {
        "type": "audio_start",
        "sentence_index": sentence_index,
        "total_sentences": total_sentences
    })

    CHUNK_SIZE = 8192
    for j in range(0, len(audio_data), CHUNK_SIZE):
        if state["cancel_generation"]:
            break
        chunk = audio_data[j:j + CHUNK_SIZE]
        await ws_manager.send_bytes(client_id, chunk)
        await asyncio.sleep(0)

    await ws_manager.send_json(client_id, {
        "type": "audio_end",
        "sentence_index": sentence_index
    })


async def generate_and_stream_response(
    client_id: str,
    user_text: str,
    conversation: List[dict],
    enable_thinking: bool = False
):
    """Generate LLM response and stream TTS in parallel for each sentence."""
    from vllm import SamplingParams
    import time

    state = ws_manager.get_state(client_id)
    if not state:
        return

    state["is_generating"] = True
    state["cancel_generation"] = False

    start_time = time.time()
    logger.info("=" * 50)
    logger.info("[WS-LLM] Processing: %s", user_text[:100])

    # Build prompt
    tts_instruction = """You are a helpful voice assistant. Your responses will be read aloud by a text-to-speech system.

CRITICAL RULES:
1. Write ONLY in complete, grammatically correct sentences that flow naturally when spoken aloud.
2. NEVER use bullet points, numbered lists, dashes, or any list formatting.
3. NEVER use markdown like ** or ## or any special formatting.
4. NEVER use colons followed by lists.
5. Instead of listing items, weave them into natural flowing paragraphs.
6. Keep responses concise - 2-4 sentences maximum.
7. Do NOT use emojis or special characters.

Respond conversationally as if speaking to someone."""

    prompt = f"<|im_start|>system\n{tts_instruction}<|im_end|>\n"

    for msg in conversation:
        if msg["role"] == "user":
            prompt += f"<|im_start|>user\n{msg['content']}<|im_end|>\n"
        elif msg["role"] == "assistant":
            prompt += f"<|im_start|>assistant\n{msg['content']}<|im_end|>\n"

    user_content = user_text + (" /no_think" if not enable_thinking else "")
    prompt += f"<|im_start|>user\n{user_content}<|im_end|>\n"

    if enable_thinking:
        prompt += "<|im_start|>assistant\n<think>\n"
    else:
        prompt += "<|im_start|>assistant\n"

    sampling_params = SamplingParams(
        temperature=0.7,
        max_tokens=1024,
        stop=["<|im_end|>", "<|endoftext|>"],
    )

    # Notify client that LLM started
    await ws_manager.send_json(client_id, {"type": "llm_start"})

    # Generate LLM response in thread pool
    def generate():
        return llm.generate([prompt], sampling_params)

    try:
        outputs = await asyncio.to_thread(generate)
        generated_text = outputs[0].outputs[0].text
    except Exception as e:
        logger.error("[WS-LLM] Generation error: %s", str(e))
        state["is_generating"] = False
        return

    if state["cancel_generation"]:
        state["is_generating"] = False
        return

    # Handle thinking tags
    thinking = None
    content = generated_text
    if "</think>" in generated_text:
        parts = generated_text.split("</think>")
        if enable_thinking:
            thinking = parts[0].replace("<think>", "").strip()
            await ws_manager.send_json(client_id, {"type": "thinking", "content": thinking})
        content = parts[1].strip() if len(parts) > 1 else parts[0].strip()

    content = content.replace("<think>", "").replace("</think>", "").strip()

    # Send content to client
    await ws_manager.send_json(client_id, {"type": "llm_content", "content": content})

    # Split into sentences for parallel TTS
    sentence_buffer = SentenceBuffer()
    sentences = []
    for char in content:
        sentence = sentence_buffer.add_token(char)
        if sentence:
            sentences.append(sentence)
    remaining = sentence_buffer.flush()
    if remaining:
        sentences.append(remaining)

    logger.info("[WS-LLM] Split into %d sentences, starting parallel TTS", len(sentences))
    for i, s in enumerate(sentences):
        logger.info("[WS-LLM] Sentence %d: %s", i, s)

    # Generate all TTS in parallel (just fetch audio, don't send yet)
    tts_tasks = []
    for i, sentence in enumerate(sentences):
        if state["cancel_generation"]:
            break
        task = asyncio.create_task(
            generate_tts_for_sentence(sentence, i)
        )
        tts_tasks.append(task)

    # Send audio in order as each TTS completes (parallel TTS, ordered sending)
    # All TTS tasks are already running in parallel - we just await them in order
    # This means we send sentence 0 as soon as it's ready, then 1, etc.
    # If sentence 1 finishes before sentence 0, it waits (maintains order)
    total_sentences = len(sentences)
    for i, task in enumerate(tts_tasks):
        if state["cancel_generation"]:
            break
        try:
            result = await task  # Wait for this specific sentence's TTS
            if isinstance(result, dict) and result.get("audio"):
                logger.info("[WS-TTS] Sending audio for sentence %d (%d bytes)", i, len(result["audio"]))
                await send_audio_to_client(client_id, result["audio"], i, total_sentences)
            else:
                logger.warning("[WS-TTS] No audio for sentence %d", i)
        except Exception as e:
            logger.error("[WS-TTS] Error for sentence %d: %s", i, str(e))

    # Update conversation history
    state["conversation"].append({"role": "user", "content": user_text})
    state["conversation"].append({"role": "assistant", "content": content})

    elapsed = time.time() - start_time
    logger.info("[WS] Total processing time: %.2f seconds", elapsed)
    logger.info("=" * 50)

    # Signal completion
    await ws_manager.send_json(client_id, {"type": "generation_complete", "content": content})
    state["is_generating"] = False
    torch.cuda.empty_cache()


@app.websocket("/ws/conversation")
async def websocket_conversation(websocket: WebSocket):
    """Real-time voice conversation WebSocket endpoint."""
    import uuid
    import time

    client_id = str(uuid.uuid4())[:8]
    await ws_manager.connect(websocket, client_id)

    audio_buffer = bytearray()
    is_receiving_audio = False

    try:
        while True:
            message = await websocket.receive()

            if message["type"] == "websocket.disconnect":
                break

            if "bytes" in message:
                # Binary audio data (PCM16)
                if is_receiving_audio:
                    audio_buffer.extend(message["bytes"])

            elif "text" in message:
                try:
                    data = json.loads(message["text"])
                    msg_type = data.get("type")

                    if msg_type == "audio_start":
                        # Start receiving audio
                        is_receiving_audio = True
                        audio_buffer = bytearray()
                        logger.info("[WS] Client %s started audio", client_id)

                    elif msg_type == "audio_end":
                        # Process accumulated audio
                        is_receiving_audio = False
                        logger.info("[WS] Client %s sent %d bytes audio", client_id, len(audio_buffer))

                        if len(audio_buffer) > 0:
                            # Transcribe
                            await ws_manager.send_json(client_id, {"type": "transcribing"})

                            try:
                                transcribed_text = await process_asr_from_bytes(bytes(audio_buffer))
                                logger.info("[WS-ASR] Transcribed: %s", transcribed_text)

                                if transcribed_text:
                                    await ws_manager.send_json(client_id, {
                                        "type": "transcription",
                                        "text": transcribed_text
                                    })

                                    # Generate response
                                    state = ws_manager.get_state(client_id)
                                    if state:
                                        await generate_and_stream_response(
                                            client_id,
                                            transcribed_text,
                                            state["conversation"]
                                        )
                            except Exception as e:
                                logger.error("[WS-ASR] Error: %s", str(e))
                                await ws_manager.send_json(client_id, {
                                    "type": "error",
                                    "message": f"Transcription error: {str(e)}"
                                })

                        audio_buffer = bytearray()

                    elif msg_type == "text_input":
                        # Direct text input
                        text = data.get("text", "").strip()
                        if text:
                            state = ws_manager.get_state(client_id)
                            if state:
                                await generate_and_stream_response(
                                    client_id,
                                    text,
                                    state["conversation"],
                                    data.get("enable_thinking", False)
                                )

                    elif msg_type == "interrupt":
                        # User interrupted
                        ws_manager.cancel_generation(client_id)
                        logger.info("[WS] Client %s interrupted", client_id)
                        await ws_manager.send_json(client_id, {"type": "interrupted"})

                    elif msg_type == "config":
                        # Session configuration
                        config = data.get("config", {})
                        logger.info("[WS] Client %s config: %s", client_id, config)

                except json.JSONDecodeError:
                    logger.error("[WS] Invalid JSON from client %s", client_id)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error("[WS] Error with client %s: %s", client_id, str(e))
    finally:
        ws_manager.disconnect(client_id)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        ssl_keyfile="/home/ubuntu/qwen/chatbot-ui/certs/key.pem",
        ssl_certfile="/home/ubuntu/qwen/chatbot-ui/certs/cert.pem"
    )
