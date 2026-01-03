#!/usr/bin/env python3
"""
Performance benchmark script for voicebot
Tests end-to-end latency and throughput
"""

import asyncio
import websockets
import json
import time
import statistics
import wave
import sys
from pathlib import Path
from typing import List, Dict
import argparse

class VoicebotBenchmark:
    def __init__(self, ws_url: str = "ws://localhost:3001/ws"):
        self.ws_url = ws_url
        self.results = []

    async def benchmark_single_request(self, audio_file: str, request_id: int = 0) -> Dict:
        """Benchmark a single voice request"""
        metrics = {
            'request_id': request_id,
            'audio_file': audio_file,
            'start_time': None,
            'first_audio_time': None,
            'end_time': None,
            'ttfa': None,  # Time to first audio
            'total_time': None,
            'transcript': None,
            'response_text': None,
            'audio_chunks_received': 0,
            'error': None
        }

        try:
            # Read audio file
            with open(audio_file, 'rb') as f:
                audio_data = f.read()

            metrics['start_time'] = time.time()

            async with websockets.connect(self.ws_url) as ws:
                # Send audio
                await ws.send(json.dumps({
                    "type": "audio",
                    "data": list(audio_data)
                }))

                # Receive responses
                first_audio = True
                async for message in ws:
                    msg = json.loads(message)

                    if msg['type'] == 'transcript':
                        metrics['transcript'] = msg['text']

                    elif msg['type'] == 'response':
                        metrics['response_text'] = msg['text']

                    elif msg['type'] == 'audio':
                        metrics['audio_chunks_received'] += 1
                        if first_audio:
                            metrics['first_audio_time'] = time.time()
                            metrics['ttfa'] = metrics['first_audio_time'] - metrics['start_time']
                            first_audio = False

                    elif msg['type'] == 'done':
                        metrics['end_time'] = time.time()
                        metrics['total_time'] = metrics['end_time'] - metrics['start_time']
                        break

                    elif msg['type'] == 'error':
                        metrics['error'] = msg['message']
                        break

        except Exception as e:
            metrics['error'] = str(e)
            metrics['end_time'] = time.time()
            if metrics['start_time']:
                metrics['total_time'] = metrics['end_time'] - metrics['start_time']

        return metrics

    async def benchmark_concurrent_requests(self, audio_file: str, num_requests: int) -> List[Dict]:
        """Benchmark multiple concurrent requests"""
        print(f"\n🔄 Running {num_requests} concurrent requests...")

        tasks = [
            self.benchmark_single_request(audio_file, i)
            for i in range(num_requests)
        ]

        start = time.time()
        results = await asyncio.gather(*tasks)
        elapsed = time.time() - start

        print(f"✅ Completed in {elapsed:.2f}s")
        print(f"📊 Throughput: {num_requests/elapsed:.2f} requests/second")

        return results

    def print_statistics(self, results: List[Dict]):
        """Print benchmark statistics"""
        successful = [r for r in results if r['error'] is None and r['ttfa'] is not None]
        failed = [r for r in results if r['error'] is not None]

        if not successful:
            print("\n❌ All requests failed!")
            for r in failed:
                print(f"  Request {r['request_id']}: {r['error']}")
            return

        ttfa_values = [r['ttfa'] for r in successful]
        total_time_values = [r['total_time'] for r in successful]

        print("\n" + "="*60)
        print("📊 BENCHMARK RESULTS")
        print("="*60)

        print(f"\n✅ Successful requests: {len(successful)}/{len(results)}")
        if failed:
            print(f"❌ Failed requests: {len(failed)}")

        print("\n⏱️  TIME TO FIRST AUDIO (TTFA):")
        print(f"  Min:    {min(ttfa_values)*1000:.0f}ms")
        print(f"  Max:    {max(ttfa_values)*1000:.0f}ms")
        print(f"  Mean:   {statistics.mean(ttfa_values)*1000:.0f}ms")
        print(f"  Median: {statistics.median(ttfa_values)*1000:.0f}ms")
        if len(ttfa_values) > 1:
            print(f"  StdDev: {statistics.stdev(ttfa_values)*1000:.0f}ms")

        print("\n🕐 TOTAL RESPONSE TIME:")
        print(f"  Min:    {min(total_time_values):.2f}s")
        print(f"  Max:    {max(total_time_values):.2f}s")
        print(f"  Mean:   {statistics.mean(total_time_values):.2f}s")
        print(f"  Median: {statistics.median(total_time_values):.2f}s")
        if len(total_time_values) > 1:
            print(f"  StdDev: {statistics.stdev(total_time_values):.2f}s")

        print("\n📦 AUDIO CHUNKS:")
        chunks = [r['audio_chunks_received'] for r in successful]
        print(f"  Mean:   {statistics.mean(chunks):.0f} chunks/response")

        print("\n💬 SAMPLE RESPONSES:")
        for i, r in enumerate(successful[:3]):
            print(f"\n  Request {r['request_id']}:")
            print(f"    Transcript: {r['transcript'][:80]}...")
            print(f"    Response:   {r['response_text'][:80]}...")
            print(f"    TTFA:       {r['ttfa']*1000:.0f}ms")
            print(f"    Total:      {r['total_time']:.2f}s")

        if failed:
            print("\n❌ ERRORS:")
            for r in failed:
                print(f"  Request {r['request_id']}: {r['error']}")

        print("\n" + "="*60)

    def save_results(self, results: List[Dict], output_file: str = "benchmark_results.json"):
        """Save results to JSON file"""
        with open(output_file, 'w') as f:
            json.dump(results, f, indent=2)
        print(f"\n💾 Results saved to {output_file}")


async def main():
    parser = argparse.ArgumentParser(description='Benchmark voicebot performance')
    parser.add_argument('--audio', type=str, required=True, help='Path to test audio file (WAV)')
    parser.add_argument('--url', type=str, default='ws://localhost:3001/ws', help='WebSocket URL')
    parser.add_argument('--concurrent', type=int, default=1, help='Number of concurrent requests')
    parser.add_argument('--iterations', type=int, default=5, help='Number of iterations (for sequential tests)')
    parser.add_argument('--output', type=str, default='benchmark_results.json', help='Output file')

    args = parser.parse_args()

    # Validate audio file
    if not Path(args.audio).exists():
        print(f"❌ Audio file not found: {args.audio}")
        sys.exit(1)

    benchmark = VoicebotBenchmark(args.url)

    if args.concurrent > 1:
        # Concurrent test
        results = await benchmark.benchmark_concurrent_requests(args.audio, args.concurrent)
    else:
        # Sequential test with multiple iterations
        print(f"\n🔄 Running {args.iterations} sequential requests...")
        results = []
        for i in range(args.iterations):
            print(f"  Request {i+1}/{args.iterations}...", end=' ')
            result = await benchmark.benchmark_single_request(args.audio, i)
            results.append(result)
            if result['error']:
                print(f"❌ {result['error']}")
            else:
                print(f"✅ TTFA: {result['ttfa']*1000:.0f}ms, Total: {result['total_time']:.2f}s")

    benchmark.print_statistics(results)
    benchmark.save_results(results, args.output)


if __name__ == '__main__':
    asyncio.run(main())
