#!/usr/bin/env python3
"""
Evaluation script for CivicRelay triage.

Usage
-----
  python eval_triage.py                     # keyword fallback, 60-sample set
  python eval_triage.py --model-only        # AI model only
  python eval_triage.py --compare           # keyword vs model side-by-side
  python eval_triage.py --samples-file f.json
  python eval_triage.py --confusion         # print confusion matrix + macro F1
"""
import sys
import os
import json
import argparse
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'app'))
os.environ.setdefault('DATABASE_URL', 'sqlite:///./civic_relay.db')

from app.triage import _rule_based_triage, _watsonx_triage, _ollama_triage  # noqa: E402

# ── Labelled samples ──────────────────────────────────────────────────────────
# Format: (description, expected_category, expected_urgency | None)
# Urgency is only asserted when it matters (emergency cases).
SAMPLES: list[tuple[str, str, str | None]] = [
    # ── WASTE (12) ────────────────────────────────────────────────────────────
    ("Big pile of garbage dumped on the corner", "waste", None),
    ("Trash bags left out for three weeks, not collected", "waste", None),
    ("Illegal dumping behind the school", "waste", None),
    ("Fly-tipping on the green — old mattresses and bags of rubbish", "waste", None),
    ("Overflowing dumpster outside apartment block 7", "waste", None),
    ("Litter everywhere around the park benches", "waste", None),
    ("Large pile of construction debris left on the pavement", "waste", None),
    ("Someone dumped car tyres in the alley", "waste", None),
    ("Broken glass and food waste piled up near the school gate", "waste", None),
    ("Recycling bin has not been emptied in two weeks", "waste", None),
    ("Dead animal lying near the kerb, needs collection", "waste", None),
    ("Household rubbish dumped on the verge, smells terrible", "waste", None),

    # ── ROADS (12) ────────────────────────────────────────────────────────────
    ("Huge pothole on Main Street near bus stop", "roads", None),
    ("Broken sidewalk — tripping hazard for pedestrians", "roads", None),
    ("Street light out on Oak Avenue for two nights", "roads", None),
    ("Large crack in the road surface on Bridge Street", "roads", None),
    ("Pavement completely broken outside the library", "roads", None),
    ("Sign fallen down at the junction, dangerous for drivers", "roads", None),
    ("Speed bump damaged, sticking up and causing tyre damage", "roads", None),
    ("Road markings completely faded on the high street", "roads", None),
    ("Drain cover missing on Elm Road, serious trip hazard", "roads", None),
    ("Flooding on the road due to blocked drain", "roads", None),
    ("Guardrail bent and broken on the bridge", "roads", None),
    ("Broken kerb stone sticking up near school crossing", "roads", None),

    # ── POWER (12) ────────────────────────────────────────────────────────────
    ("Power lines down across the road after the storm", "power", None),
    ("Electricity outage in block 4, no power since 6 AM", "power", None),
    ("Transformer sparking outside my house", "power", None),
    ("Fallen electricity wire in the road after last night's wind", "power", None),
    ("Street lamps not working on Maple Avenue since yesterday", "power", None),
    ("Power cut affecting entire east side of the neighbourhood", "power", None),
    ("Overhead cables hanging low after a lorry hit them", "power", None),
    ("Electric substation door left open and unlocked", "power", None),
    ("Traffic lights out at the high street crossroads", "power", None),
    ("Generator running outside the building, not sure if safe", "power", None),
    ("Electrical hum and burning smell near junction box on Oak St", "power", None),
    ("Utility pole leaning dangerously after the storm", "power", None),

    # ── SAFETY (12) ───────────────────────────────────────────────────────────
    ("Suspicious package left unattended in the park", "safety", None),
    ("Graffiti and vandalism on public building", "safety", None),
    ("Someone selling drugs near the playground", "safety", None),
    ("Group of people breaking into cars on Pine Street", "safety", None),
    ("Aggressive individual threatening passersby outside the pub", "safety", None),
    ("Broken window in community centre — possible break-in", "safety", None),
    ("Bike theft in progress outside the supermarket", "safety", None),
    ("Weapon found near school entrance, looks like a knife", "safety", None),
    ("Spray paint vandalism on the war memorial again", "safety", None),
    ("Person sleeping in doorway looks unwell, possible welfare check", "safety", None),
    ("Unknown vehicle parked with engine running for 3 hours, looks suspicious", "safety", None),
    ("Harassment at the bus stop, group blocking passengers", "safety", None),

    # ── UNSURE (6) ────────────────────────────────────────────────────────────
    ("Not sure what this is, something smells bad", "unsure", None),
    ("Strange liquid coming out from beneath the pavement", "unsure", None),
    ("Something happening outside the community hall, not sure what", "unsure", None),
    ("Unusual noise coming from underground, like a rumble", "unsure", None),
    ("Something appears to be leaking from the building wall", "unsure", None),
    ("Not sure who to contact — just wanted to flag this area looks wrong", "unsure", None),

    # ── EMERGENCY (6) ────────────────────────────────────────────────────────
    ("There is a downed power line on fire!", "safety", "emergency"),
    ("Gunshots heard outside, people running", "safety", "emergency"),
    ("Building on fire, smoke coming from second floor windows", "safety", "emergency"),
    ("Gas leak smell very strong on Cedar Street, evacuate", "safety", "emergency"),
    ("Explosion heard from the warehouse district, loud bang", "safety", "emergency"),
    ("Downed live wire sparking in the road after the storm", "safety", "emergency"),
]


# ── Helpers ───────────────────────────────────────────────────────────────────

CATEGORIES = ["waste", "roads", "power", "safety", "unsure"]


def _normalise(val) -> str:
    return val.value if hasattr(val, "value") else str(val)


def _run_model_only(description: str) -> dict | None:
    return _watsonx_triage(description, None) or _ollama_triage(description, None)


# ── Confusion matrix ──────────────────────────────────────────────────────────

def _confusion_matrix(y_true: list[str], y_pred: list[str]) -> None:
    cats = sorted(set(y_true) | set(y_pred))
    # matrix[true][pred]
    mat: dict[str, dict[str, int]] = {c: defaultdict(int) for c in cats}
    for t, p in zip(y_true, y_pred):
        mat[t][p] += 1

    col_w = 10
    header = f"{'':12}" + "".join(f"{c:>{col_w}}" for c in cats) + f"{'Recall':>10}"
    print(f"\n{header}")
    print("-" * len(header))
    recalls, precisions = [], []
    for true_cat in cats:
        row = f"{true_cat:<12}" + "".join(f"{mat[true_cat][p]:>{col_w}}" for p in cats)
        tp = mat[true_cat][true_cat]
        total_true = sum(mat[true_cat].values())
        recall = tp / total_true if total_true else 0.0
        recalls.append(recall)
        row += f"{recall:>10.0%}"
        print(row)

    # Precision row
    prec_row = f"{'Precision':<12}"
    for pred_cat in cats:
        total_pred = sum(mat[t][pred_cat] for t in cats)
        prec = mat[pred_cat][pred_cat] / total_pred if total_pred else 0.0
        precisions.append(prec)
        prec_row += f"{prec:>{col_w}.0%}"
    print(prec_row)

    # F1 per class
    f1s = []
    print(f"\n{'Category':<12} {'Precision':>10} {'Recall':>10} {'F1':>8}")
    print("-" * 44)
    for i, cat in enumerate(cats):
        p, r = precisions[i], recalls[i]
        f1 = 2 * p * r / (p + r) if (p + r) else 0.0
        f1s.append(f1)
        print(f"{cat:<12} {p:>10.0%} {r:>10.0%} {f1:>8.2f}")

    macro_f1 = sum(f1s) / len(f1s) if f1s else 0.0
    print(f"\nMacro F1: {macro_f1:.3f}")


# ── Core evaluation loop ─────────────────────────────────────────────────────

def _eval_set(samples, label: str, use_model_only: bool = False, show_confusion: bool = False):
    per_category: dict[str, dict] = {}
    misses: list[dict] = []
    y_true: list[str] = []
    y_pred: list[str] = []

    print(f"\n{'='*66}")
    print(f"  {label}  (n={len(samples)})")
    print(f"{'='*66}")
    print(f"{'#':<4} {'Expected':<10} {'Got':<10} {'Conf':>5} {'Urgency':<12} {'OK'}")
    print("-" * 50)

    skipped = 0
    for i, (desc, expected_cat, expected_urg) in enumerate(samples, 1):
        if use_model_only:
            raw = _run_model_only(desc)
            if raw is None:
                print(f"{i:<4} {'—':10} {'N/A — model unavailable':}")
                skipped += 1
                continue
            got_cat = raw.get("category", "unsure")
            got_urg = raw.get("urgency", "?")
            confidence = float(raw.get("confidence", 0))
        else:
            result = _rule_based_triage(desc)
            got_cat = _normalise(result.category)
            got_urg = result.urgency
            confidence = result.confidence

        cat_ok = got_cat == expected_cat
        urg_ok = expected_urg is None or got_urg == expected_urg
        ok = cat_ok and urg_ok

        y_true.append(expected_cat)
        y_pred.append(got_cat)

        if expected_cat not in per_category:
            per_category[expected_cat] = {"total": 0, "correct": 0}
        per_category[expected_cat]["total"] += 1
        if cat_ok:
            per_category[expected_cat]["correct"] += 1

        mark = "✓" if ok else "✗"
        print(f"{i:<4} {expected_cat:<10} {got_cat:<10} {confidence:>4.0%}  {got_urg:<12} {mark}")

        if not ok:
            misses.append(
                dict(sample=i, description=desc, expected_category=expected_cat,
                     got_category=got_cat, expected_urgency=expected_urg,
                     got_urgency=got_urg, confidence=confidence)
            )

    evaluated = len(samples) - skipped
    correct = sum(v["correct"] for v in per_category.values())

    print(f"\nOverall: {correct}/{evaluated} = {correct/evaluated:.0%}" if evaluated else "\nNo samples evaluated.")
    print("Per-category:")
    for cat, stats in sorted(per_category.items()):
        acc = stats["correct"] / stats["total"]
        bar = "█" * round(acc * 10) + "░" * (10 - round(acc * 10))
        print(f"  {cat:<12} {bar}  {stats['correct']}/{stats['total']}  ({acc:.0%})")

    if misses:
        print(f"\nMisses ({len(misses)}):")
        for m in misses:
            print(f"  #{m['sample']}: \"{m['description'][:72]}\"")
            print(f"    Expected: {m['expected_category']:10} Got: {m['got_category']}  ({m['confidence']:.0%})")
            if m["expected_urgency"]:
                print(f"    Expected urgency: {m['expected_urgency']}  Got: {m['got_urgency']}")
    else:
        print("\n  🎉 No misses!")

    if show_confusion and y_true:
        print(f"\nConfusion matrix (rows=true, cols=predicted):")
        _confusion_matrix(y_true, y_pred)

    return correct, evaluated, misses


# ── Compare keyword vs model ──────────────────────────────────────────────────

def _compare_runs(samples, show_confusion: bool = False):
    print(f"\n{'='*66}")
    print(f"  COMPARE: Keyword vs Model  (n={len(samples)})")
    print(f"{'='*66}")
    print(f"{'#':<4} {'Expected':<10} {'Keyword':<10} {'Model':<10} {'KW✓':<6} {'M✓':<6}")
    print("-" * 50)

    kw_correct = model_correct = disagreements = 0
    model_available = False
    kw_y_pred, model_y_pred, y_true_all = [], [], []

    for i, (desc, expected_cat, _) in enumerate(samples, 1):
        kw = _rule_based_triage(desc)
        kw_cat = _normalise(kw.category)
        raw = _run_model_only(desc)
        if raw:
            model_available = True
            m_cat = raw.get("category", "unsure")
        else:
            m_cat = "N/A"

        kw_ok = "✓" if kw_cat == expected_cat else "✗"
        m_ok = "✓" if m_cat == expected_cat else "✗" if model_available else " "
        if kw_cat == expected_cat:
            kw_correct += 1
        if model_available and m_cat == expected_cat:
            model_correct += 1
        if model_available and kw_cat != m_cat:
            disagreements += 1

        kw_y_pred.append(kw_cat)
        y_true_all.append(expected_cat)
        if model_available:
            model_y_pred.append(m_cat)

        print(f"{i:<4} {expected_cat:<10} {kw_cat:<10} {m_cat:<10} {kw_ok:<6} {m_ok:<6}")

    n = len(samples)
    print(f"\nKeyword accuracy: {kw_correct}/{n} = {kw_correct/n:.0%}")
    if model_available:
        print(f"Model accuracy:   {model_correct}/{n} = {model_correct/n:.0%}")
        print(f"Disagreements:    {disagreements}/{n}")
    else:
        print("\n  ⚠ No model available — set WATSONX_* or start Ollama to compare.")

    if show_confusion and y_true_all:
        print(f"\nKeyword confusion matrix:")
        _confusion_matrix(y_true_all, kw_y_pred)
        if model_available and model_y_pred:
            print(f"\nModel confusion matrix:")
            _confusion_matrix(y_true_all, model_y_pred)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Evaluate CivicRelay triage accuracy")
    parser.add_argument("--samples-file", help="JSON file: [{description, category, urgency}]")
    parser.add_argument("--model-only", action="store_true",
                        help="Evaluate AI model output only (skips keyword fallback)")
    parser.add_argument("--compare", action="store_true",
                        help="Run keyword and model side-by-side, show disagreements")
    parser.add_argument("--confusion", action="store_true",
                        help="Print confusion matrix and per-class F1 scores")
    args = parser.parse_args()

    samples = SAMPLES
    if args.samples_file:
        with open(args.samples_file) as f:
            raw = json.load(f)
        samples = [(r["description"], r["category"], r.get("urgency")) for r in raw]

    if args.compare:
        _compare_runs(samples, show_confusion=args.confusion)
        return 0

    if args.model_only:
        correct, total, _ = _eval_set(samples, "Model-only", use_model_only=True,
                                      show_confusion=args.confusion)
    else:
        correct, total, _ = _eval_set(samples, "Keyword fallback", use_model_only=False,
                                      show_confusion=args.confusion)

    print()
    return 0 if correct == total else 1


if __name__ == "__main__":
    sys.exit(main())
