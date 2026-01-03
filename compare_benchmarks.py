#!/usr/bin/env python3
"""
Compare benchmark results before and after optimizations
"""

import json
import sys
import statistics
from pathlib import Path
import argparse


def load_results(filepath: str):
    """Load benchmark results from JSON file"""
    with open(filepath, 'r') as f:
        return json.load(f)


def calculate_stats(results):
    """Calculate statistics from benchmark results"""
    successful = [r for r in results if r['error'] is None and r.get('ttfa') is not None]

    if not successful:
        return None

    ttfa_values = [r['ttfa'] for r in successful]
    total_time_values = [r['total_time'] for r in successful]

    return {
        'count': len(successful),
        'failed': len(results) - len(successful),
        'ttfa': {
            'min': min(ttfa_values),
            'max': max(ttfa_values),
            'mean': statistics.mean(ttfa_values),
            'median': statistics.median(ttfa_values),
            'stdev': statistics.stdev(ttfa_values) if len(ttfa_values) > 1 else 0
        },
        'total_time': {
            'min': min(total_time_values),
            'max': max(total_time_values),
            'mean': statistics.mean(total_time_values),
            'median': statistics.median(total_time_values),
            'stdev': statistics.stdev(total_time_values) if len(total_time_values) > 1 else 0
        }
    }


def compare_results(before_file: str, after_file: str):
    """Compare two benchmark results"""
    before = load_results(before_file)
    after = load_results(after_file)

    before_stats = calculate_stats(before)
    after_stats = calculate_stats(after)

    if not before_stats or not after_stats:
        print("❌ Error: Insufficient data in one or both result files")
        sys.exit(1)

    print("\n" + "="*80)
    print("📊 BENCHMARK COMPARISON")
    print("="*80)

    print(f"\n📁 Before: {before_file}")
    print(f"   Successful: {before_stats['count']}/{before_stats['count'] + before_stats['failed']}")

    print(f"\n📁 After:  {after_file}")
    print(f"   Successful: {after_stats['count']}/{after_stats['count'] + after_stats['failed']}")

    # TTFA comparison
    print("\n⏱️  TIME TO FIRST AUDIO (TTFA)")
    print("-"*80)
    print(f"{'Metric':<15} {'Before':<15} {'After':<15} {'Change':<20}")
    print("-"*80)

    def print_metric(name, before_val, after_val, unit='ms', inverse=False):
        """Print a metric comparison"""
        if unit == 'ms':
            before_display = f"{before_val*1000:.0f}ms"
            after_display = f"{after_val*1000:.0f}ms"
            diff = (after_val - before_val) * 1000
            diff_display = f"{diff:+.0f}ms"
        else:
            before_display = f"{before_val:.2f}s"
            after_display = f"{after_val:.2f}s"
            diff = after_val - before_val
            diff_display = f"{diff:+.2f}s"

        # Calculate percentage change
        pct_change = ((after_val - before_val) / before_val) * 100
        pct_display = f"({pct_change:+.1f}%)"

        # Determine if this is an improvement
        is_improvement = (pct_change < 0) if not inverse else (pct_change > 0)
        emoji = "✅" if is_improvement else "⚠️"

        print(f"{name:<15} {before_display:<15} {after_display:<15} {diff_display:<10} {pct_display:<9} {emoji}")

    print_metric("Mean", before_stats['ttfa']['mean'], after_stats['ttfa']['mean'])
    print_metric("Median", before_stats['ttfa']['median'], after_stats['ttfa']['median'])
    print_metric("Min", before_stats['ttfa']['min'], after_stats['ttfa']['min'])
    print_metric("Max", before_stats['ttfa']['max'], after_stats['ttfa']['max'])

    # Total time comparison
    print("\n🕐 TOTAL RESPONSE TIME")
    print("-"*80)
    print(f"{'Metric':<15} {'Before':<15} {'After':<15} {'Change':<20}")
    print("-"*80)

    print_metric("Mean", before_stats['total_time']['mean'], after_stats['total_time']['mean'], unit='s')
    print_metric("Median", before_stats['total_time']['median'], after_stats['total_time']['median'], unit='s')
    print_metric("Min", before_stats['total_time']['min'], after_stats['total_time']['min'], unit='s')
    print_metric("Max", before_stats['total_time']['max'], after_stats['total_time']['max'], unit='s')

    # Overall assessment
    print("\n" + "="*80)
    print("🎯 OVERALL ASSESSMENT")
    print("="*80)

    ttfa_improvement = ((before_stats['ttfa']['mean'] - after_stats['ttfa']['mean']) / before_stats['ttfa']['mean']) * 100
    total_improvement = ((before_stats['total_time']['mean'] - after_stats['total_time']['mean']) / before_stats['total_time']['mean']) * 100

    print(f"\nTime to First Audio: {ttfa_improvement:+.1f}% change")
    print(f"Total Response Time: {total_improvement:+.1f}% change")

    if ttfa_improvement > 10:
        print("\n🎉 SIGNIFICANT IMPROVEMENT in time to first audio!")
    elif ttfa_improvement > 0:
        print("\n✅ Minor improvement in time to first audio")
    elif ttfa_improvement < -5:
        print("\n⚠️  WARNING: Performance regression detected!")
    else:
        print("\n➡️  No significant change")

    print("\n" + "="*80)


def main():
    parser = argparse.ArgumentParser(description='Compare benchmark results')
    parser.add_argument('before', help='Before benchmark results (JSON)')
    parser.add_argument('after', help='After benchmark results (JSON)')

    args = parser.parse_args()

    if not Path(args.before).exists():
        print(f"❌ File not found: {args.before}")
        sys.exit(1)

    if not Path(args.after).exists():
        print(f"❌ File not found: {args.after}")
        sys.exit(1)

    compare_results(args.before, args.after)


if __name__ == '__main__':
    main()
