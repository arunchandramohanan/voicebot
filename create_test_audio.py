#!/usr/bin/env python3
"""
Generate test audio files for benchmarking
Creates WAV files with synthesized speech
"""

import numpy as np
import soundfile as sf
from pathlib import Path
import sys

def generate_test_audio(text: str, duration_seconds: float, output_file: str):
    """
    Generate a simple test audio file
    For real testing, use actual recorded audio or TTS-generated samples
    """
    sample_rate = 16000

    # Generate a simple tone (in practice, use real audio)
    t = np.linspace(0, duration_seconds, int(sample_rate * duration_seconds))
    frequency = 440  # A4 note
    audio = np.sin(2 * np.pi * frequency * t) * 0.3

    # Add some variation to simulate speech
    audio += np.random.normal(0, 0.05, audio.shape)

    # Ensure audio is in the right format
    audio = audio.astype(np.float32)

    # Save as WAV
    sf.write(output_file, audio, sample_rate)
    print(f"✅ Generated test audio: {output_file}")
    print(f"   Duration: {duration_seconds}s")
    print(f"   Sample rate: {sample_rate}Hz")
    print(f"   Size: {Path(output_file).stat().st_size / 1024:.1f}KB")


if __name__ == '__main__':
    output_dir = Path('test_audio')
    output_dir.mkdir(exist_ok=True)

    # Generate test files of various lengths
    test_cases = [
        ("Short query (2s)", 2.0, "test_short.wav"),
        ("Medium query (5s)", 5.0, "test_medium.wav"),
        ("Long query (10s)", 10.0, "test_long.wav"),
    ]

    print("\n🎵 Generating test audio files...")
    print("="*60)

    for name, duration, filename in test_cases:
        output_path = output_dir / filename
        generate_test_audio(name, duration, str(output_path))
        print()

    print("="*60)
    print("\n📝 NOTE: These are synthetic tones for basic testing.")
    print("For realistic benchmarks, use actual voice recordings or")
    print("record audio samples with: arecord -f cd -d 5 test_audio/real_voice.wav")
    print("\nOr use text-to-speech to generate realistic test samples.")
