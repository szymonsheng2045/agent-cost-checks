"""Optional plain text output. Default JSON stays machine-readable."""
import json
from pathlib import Path


def labels(language):
    entries = json.loads(Path(__file__).with_name("receipt_labels.json").read_text(encoding="utf8"))
    return {key: values[language] for key, values in entries.items()}


def render(report, language, demo=False):
    t = labels(language)
    lines = [(t["example"] + " · " if demo else "") + t["title"], t[report["result"]]]
    for k in ("attempts", "matched", "unresolved", "repeated_observations"):
        lines.append(f"{t[k]}  {report[k]}")
    if "operations" in report:
        for key in ("requests", "mapped_sends", "unmapped_sends", "with_multiple_results",
                    "with_multiple_effects", "with_effect_ids"):
            lines.append(f"{t[key]}  {report['operations'][key]}")
    else:
        lines.append(t["attemptOnly"])
    lines.append(f"{t['findings']}  {len(report['issues'])}")
    for item in report["issues"]:
        lines.append(", ".join(item["lines"]) + "  " + t[item["reason"]])
    lines.append(t["limit"])
    return "\n".join(lines) + "\n"
