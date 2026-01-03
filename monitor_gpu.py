#!/usr/bin/env python3
"""
Monitor GPU utilization during benchmark tests
"""

import subprocess
import time
import sys
import argparse
from datetime import datetime

def get_gpu_stats():
    """Get GPU utilization and memory usage"""
    try:
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=index,utilization.gpu,memory.used,memory.total,temperature.gpu',
             '--format=csv,noheader,nounits'],
            capture_output=True,
            text=True,
            check=True
        )

        gpus = []
        for line in result.stdout.strip().split('\n'):
            if line:
                parts = [x.strip() for x in line.split(',')]
                gpus.append({
                    'index': int(parts[0]),
                    'utilization': int(parts[1]),
                    'memory_used': int(parts[2]),
                    'memory_total': int(parts[3]),
                    'temperature': int(parts[4])
                })
        return gpus

    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def monitor_loop(interval: float = 1.0, duration: int = None, output_file: str = None):
    """Monitor GPU continuously"""
    print("\n🖥️  GPU MONITORING")
    print("="*80)
    print(f"Sampling interval: {interval}s")
    if duration:
        print(f"Duration: {duration}s")
    print("Press Ctrl+C to stop")
    print("="*80)

    start_time = time.time()
    samples = []

    try:
        while True:
            current_time = time.time()
            if duration and (current_time - start_time) > duration:
                break

            gpus = get_gpu_stats()
            if not gpus:
                print("❌ Could not query GPU stats (nvidia-smi not available)")
                sys.exit(1)

            timestamp = datetime.now().strftime('%H:%M:%S')
            elapsed = current_time - start_time

            # Print current stats
            print(f"\n[{timestamp}] +{elapsed:.1f}s")
            for gpu in gpus:
                print(f"  GPU {gpu['index']}: "
                      f"{gpu['utilization']:3d}% util  |  "
                      f"{gpu['memory_used']:5d}/{gpu['memory_total']:5d}MB  |  "
                      f"{gpu['temperature']:2d}°C")

                samples.append({
                    'timestamp': timestamp,
                    'elapsed': elapsed,
                    'gpu_index': gpu['index'],
                    **gpu
                })

            time.sleep(interval)

    except KeyboardInterrupt:
        print("\n\n⏹️  Monitoring stopped")

    # Print summary
    if samples:
        print("\n" + "="*80)
        print("📊 SUMMARY")
        print("="*80)

        # Group by GPU
        for gpu_idx in sorted(set(s['gpu_index'] for s in samples)):
            gpu_samples = [s for s in samples if s['gpu_index'] == gpu_idx]

            util_vals = [s['utilization'] for s in gpu_samples]
            mem_vals = [s['memory_used'] for s in gpu_samples]
            temp_vals = [s['temperature'] for s in gpu_samples]

            print(f"\nGPU {gpu_idx}:")
            print(f"  Utilization: avg={sum(util_vals)/len(util_vals):.1f}%, "
                  f"max={max(util_vals)}%, min={min(util_vals)}%")
            print(f"  Memory:      avg={sum(mem_vals)/len(mem_vals):.0f}MB, "
                  f"max={max(mem_vals)}MB, min={min(mem_vals)}MB")
            print(f"  Temperature: avg={sum(temp_vals)/len(temp_vals):.1f}°C, "
                  f"max={max(temp_vals)}°C")

        # Save to file if requested
        if output_file:
            import json
            with open(output_file, 'w') as f:
                json.dump(samples, f, indent=2)
            print(f"\n💾 Data saved to {output_file}")


def main():
    parser = argparse.ArgumentParser(description='Monitor GPU utilization')
    parser.add_argument('--interval', type=float, default=1.0, help='Sampling interval in seconds')
    parser.add_argument('--duration', type=int, help='Duration in seconds (runs forever if not specified)')
    parser.add_argument('--output', type=str, help='Output file for data (JSON)')

    args = parser.parse_args()

    monitor_loop(args.interval, args.duration, args.output)


if __name__ == '__main__':
    main()
