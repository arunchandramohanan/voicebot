# Performance Testing Guide

This guide explains how to measure and validate performance improvements for the voicebot.

## Quick Start

### 1. Generate Test Audio (First Time Only)

```bash
python create_test_audio.py
```

This creates test audio files in `test_audio/`:
- `test_short.wav` (2s)
- `test_medium.wav` (5s)
- `test_long.wav` (10s)

**For realistic tests**, use actual voice recordings:
```bash
# Record your own voice
arecord -f cd -d 5 test_audio/real_voice.wav

# Or use existing audio files
cp /path/to/your/audio.wav test_audio/
```

### 2. Run Baseline Benchmark (Before Optimization)

```bash
# Single request test
python benchmark.py --audio test_audio/test_medium.wav --iterations 5 --output baseline.json

# Concurrent requests test
python benchmark.py --audio test_audio/test_medium.wav --concurrent 3 --output baseline_concurrent.json
```

### 3. Make Your Optimizations

Edit code, change configurations, etc.

### 4. Run After Benchmark

```bash
# Same tests as baseline
python benchmark.py --audio test_audio/test_medium.wav --iterations 5 --output optimized.json
python benchmark.py --audio test_audio/test_medium.wav --concurrent 3 --output optimized_concurrent.json
```

### 5. Compare Results

```bash
python compare_benchmarks.py baseline.json optimized.json
python compare_benchmarks.py baseline_concurrent.json optimized_concurrent.json
```

## Key Metrics Explained

### Time to First Audio (TTFA) ⭐ Most Important
- **What**: Time from sending audio to receiving first audio chunk
- **Why**: Determines perceived responsiveness
- **Target**: <2000ms for good UX, <1000ms for excellent UX

### Total Response Time
- **What**: Complete end-to-end latency
- **Why**: Overall conversation flow
- **Target**: Depends on query length, typically 3-8s

### Throughput (Concurrent Tests)
- **What**: Requests per second under load
- **Why**: Server scalability
- **Target**: Depends on use case

## Advanced Testing

### Monitor GPU During Tests

In one terminal:
```bash
python monitor_gpu.py --interval 0.5 --output gpu_baseline.json
```

In another terminal:
```bash
python benchmark.py --audio test_audio/test_medium.wav --iterations 10
```

### Load Testing

```bash
# Test with 10 concurrent requests
python benchmark.py --audio test_audio/test_short.wav --concurrent 10

# Stress test with 50 concurrent requests
python benchmark.py --audio test_audio/test_short.wav --concurrent 50
```

### Different Query Lengths

```bash
# Test all lengths
for audio in test_audio/*.wav; do
    echo "Testing $audio..."
    python benchmark.py --audio "$audio" --iterations 3
done
```

## Server Logs

The unified_server.py already logs timing information:
- `[LLM] Processing time` - LLM inference time
- `[ASR] Processing time` - Speech-to-text time
- `[TTS] Total time` - Text-to-speech time
- `[WS] Total processing time` - End-to-end request time

Watch logs while testing:
```bash
tail -f /var/log/voicebot/unified_server.log
# Or if using systemd:
journalctl -u unified_server -f
```

## Testing Workflow Example

### Testing Sequential TTS Fix

**Before:**
```bash
# Baseline
python benchmark.py --audio test_audio/test_medium.wav --iterations 10 --output before_tts_fix.json

# Monitor GPU
python monitor_gpu.py --duration 60 --output gpu_before_tts_fix.json &

# Run test again while monitoring
python benchmark.py --audio test_audio/test_medium.wav --iterations 5
```

**After:**
```bash
# Apply fix to unified_server.py

# Restart server
sudo systemctl restart unified_server

# Run same test
python benchmark.py --audio test_audio/test_medium.wav --iterations 10 --output after_tts_fix.json

# Compare
python compare_benchmarks.py before_tts_fix.json after_tts_fix.json
```

**Expected improvement:** 200-500ms reduction in TTFA

## GPU Utilization Targets

**GPU 0 (LLM + ASR):**
- Idle: ~20-30% (model loaded)
- During ASR: 40-70%
- During LLM: 70-95%
- Peak: <100% (if sustained 100%, you're bottlenecked)

**GPU 1 (TTS):**
- Idle: ~10-20%
- During TTS: 60-90%

If GPU utilization is consistently <50%, you're bottlenecked elsewhere (CPU, I/O, network).

## Interpreting Results

### Good Signs ✅
- TTFA < 1500ms
- Total time scales linearly with response length
- GPU utilization >70% during inference
- Concurrent requests don't increase latency >50%

### Warning Signs ⚠️
- TTFA > 3000ms
- High variance in timing (stdev > 30% of mean)
- GPU utilization <50%
- Concurrent requests cause 2x+ latency increase

### Critical Issues ❌
- Any request failures
- TTFA > 5000ms
- GPU OOM errors
- Timeouts

## Tips

1. **Run multiple iterations** - Single tests are noisy, use at least 5-10 iterations
2. **Warm up the server** - First request is always slower (model loading), discard it
3. **Test during idle** - Don't test while other GPU processes are running
4. **Use realistic audio** - Synthetic tones don't test ASR properly
5. **Test different scenarios** - Short queries, long queries, multi-turn conversations
6. **Monitor system resources** - CPU, RAM, disk I/O, not just GPU

## Troubleshooting

**Benchmark script hangs:**
- Check WebSocket endpoint is running: `curl http://localhost:3001/health`
- Check server logs for errors

**High variance in results:**
- Close other applications
- Disable GPU boost/power management fluctuations
- Run more iterations

**Benchmark always fails:**
- Verify audio file format (16kHz WAV recommended)
- Check server is actually processing (watch logs)
- Try with real voice recording

## Next Steps

After establishing baseline metrics:
1. Identify biggest bottleneck (ASR? LLM? TTS? Network?)
2. Apply targeted optimization
3. Re-run benchmarks
4. Compare results
5. Iterate

Remember: **Measure first, optimize second, verify third.**
