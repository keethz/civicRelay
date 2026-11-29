#!/usr/bin/env python3
"""
Evaluation script: runs labelled sample reports through the triage service
and prints accuracy per category and every miss.

Usage:
  python eval_triage.py                          # keyword fallback only
  python eval_triage.py --model-only             # AI model only (skips keyword fallback)
  python eval_triage.py --compare                # run both and show disagreements
  python eval_triage.py --samples-file f.json    # use a custom labelled set
"""
import sys
import os
import json
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'app'))
os.environ.setdefault('DATABASE_URL', 'sqlite:///./civic_relay.db')

from app.triage import run_triage, _rule_based_triage, _watsonx_triage, _ollama_triage  # noqa: E402

SAMPLES = [
    # (description, expected_category, expected_urgency_or_None)
    ("Big pile of garbage dumped on the corner", "waste", None),
    ("Trash bags left out for three weeks, not collected", "waste", None),
    ("Illegal dumping behind the school", "waste", None),
    ("Huge pothole on Main Street near bus stop", "roads", None),
    ("Broken sidewalk — tripping hazard for pedestrians", "roads", None),
    ("Street light out on Oak Avenue for two nights", "roads", None),
    ("Power lines down across the road after the storm", "power", None),
    ("Electricity outage in block 4, no power since 6 AM", "power", None),
    ("Transformer sparking outside my house", "power", None),
    ("Suspicious package left unattended in the park", "safety", None),
    ("Graffiti and vandalism on public building", "safety", None),
    ("Someone selling drugs near the playground", "safety", None),
    ("Not sure what this is, something smells bad", "unsure", None),
    ("There is a downed power line on fire!", "safety", "emergency"),
    ("Gunshots heard outside, people running", "safety", "emergency"),
]


def _run_model_only(description: str) -> dict | None:
    """Try watsonx then Ollama; return raw dict or None if unavailable."""
    result = _watsonx_triage(description, None) or _ollama_triage(description, None)
    return result


def _normalise_cat(val) -> str:
    return val.value if hasattr(val, 'value') else str(val)


def _eval_set(samples, label: str, use_model_only: bool = False) -> tuple[int, int, list]:
    per_category: dict[str, dict] = {}
    misses: list[dict] = []

    print(f"\n{'='*62}")
    print(f"  {label}")
    print(f"{'='*62}")
    print(f"{'#':<4} {'Expected':<10} {'Got':<10} {'Conf':>5} {'Urgency':<10} {'OK'}")
    print('-' * 48)

    for i, (desc, expected_cat, expected_urg) in enumerate(samples, 1):
        if use_model_only:
            raw = _run_model_only(desc)
            if raw is None:
                print(f"{i:<4} {'N/A — model unavailable':}")
                continue
            got_cat = raw.get("category", "unsure")
            got_urg = raw.get("urgency", "?")
            confidence = float(raw.get("confidence", 0))
        else:
            result = _rule_based_triage(desc)
            got_cat = _normalise_cat(result.category)
            got_urg = result.urgency
            confidence = result.confidence

        cat_ok = got_cat == expected_cat
        urg_ok = expected_urg is None or got_urg == expected_urg
        ok = cat_ok and urg_ok

        if expected_cat not in per_category:
            per_category[expected_cat] = {'total': 0, 'correct': 0}
        per_category[expected_cat]['total'] += 1
        if cat_ok:
            per_category[expected_cat]['correct'] += 1

        status = '✓' if ok else '✗'
        print(f"{i:<4} {expected_cat:<10} {got_cat:<10} {confidence:>4.0%}  {got_urg:<10} {status}")

        if not ok:
            misses.append({
                'sample': i, 'description': desc,
                'expected_category': expected_cat, 'got_category': got_cat,
                'expected_urgency': expected_urg, 'got_urgency': got_urg,
                'confidence': confidence,
            })

    total = len(samples)
    correct = sum(v['correct'] for v in per_category.values())

    print(f"\nOverall: {correct}/{total} = {correct/total:.0%}")
    print("Per-category:")
    for cat, stats in per_category.items():
        acc = stats['correct'] / stats['total']
        bar = '█' * round(acc * 10) + '░' * (10 - round(acc * 10))
        print(f"  {cat:<12} {bar}  {stats['correct']}/{stats['total']}  ({acc:.0%})")

    if misses:
        print(f"\nMisses:")
        for m in misses:
            print(f"  #{m['sample']}: \"{m['description'][:70]}\"")
            print(f"    Expected: {m['expected_category']} | Got: {m['got_category']} ({m['confidence']:.0%})")
            if m['expected_urgency']:
                print(f"    Expected urgency: {m['expected_urgency']} | Got: {m['got_urgency']}")
    else:
        print("\n  🎉 No misses!")

    return correct, total, misses


def _compare_runs(samples):
    """Run both keyword and model, print where they disagree."""
    print(f"\n{'='*62}")
    print(f"  COMPARE: Keyword vs Model")
    print(f"{'='*62}")
    print(f"{'#':<4} {'Expected':<10} {'Keyword':<10} {'Model':<10} {'Agree'}")
    print('-' * 48)

    disagreements = 0
    model_available = False
    for i, (desc, expected_cat, _) in enumerate(samples, 1):
        kw = _rule_based_triage(desc)
        kw_cat = _normalise_cat(kw.category)

        raw = _run_model_only(desc)
        if raw:
            model_available = True
            m_cat = raw.get("category", "unsure")
        else:
            m_cat = "N/A"

        agree = '✓' if kw_cat == m_cat else '✗'
        if kw_cat != m_cat:
            disagreements += 1
        print(f"{i:<4} {expected_cat:<10} {kw_cat:<10} {m_cat:<10} {agree}")

    if not model_available:
        print("\n  ⚠ No model available — set WATSONX_* or start Ollama to compare.")
    else:
        total = len(samples)
        agree_pct = (total - disagreements) / total
        print(f"\nAgreement: {total - disagreements}/{total} = {agree_pct:.0%}  |  Disagreements: {disagreements}")


def main():
    parser = argparse.ArgumentParser(description='Evaluate CivicRelay triage accuracy')
    parser.add_argument('--samples-file', help='JSON file: [{description, category, urgency}]')
    parser.add_argument('--model-only', action='store_true', help='Evaluate AI model output only (skips keyword fallback)')
    parser.add_argument('--compare', action='store_true', help='Run both keyword and model; show disagreements')
    args = parser.parse_args()

    samples = SAMPLES
    if args.samples_file:
        with open(args.samples_file) as f:
            raw = json.load(f)
        samples = [(r['description'], r['category'], r.get('urgency')) for r in raw]

    if args.compare:
        _compare_runs(samples)
        # Also run keyword baseline for reference
        _eval_set(samples, "Keyword baseline", use_model_only=False)
        return 0

    if args.model_only:
        correct, total, _ = _eval_set(samples, "Model-only evaluation", use_model_only=True)
    else:
        correct, total, _ = _eval_set(samples, "Keyword fallback evaluation", use_model_only=False)

    print()
    return 0 if correct == total else 1


if __name__ == '__main__':
    sys.exit(main())
