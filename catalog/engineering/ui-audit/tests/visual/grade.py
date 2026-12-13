"""Check browser evidence, then optionally score a frozen, human-matched review."""

import json
from pathlib import Path
import sys


DEFECTS = {"files", "alerts", "device", "heading", "intermediate", "contrast", "delivery"}
CONTROLS = {"toolbar", "team", "edges", "day"}


def score(answers):
    if not isinstance(answers, dict) or answers.keys() != DEFECTS | CONTROLS:
        raise ValueError("grade every defect and control exactly once")
    if any(answers[k] not in ("found", "located", "missed") for k in DEFECTS):
        raise ValueError("invalid defect grade")
    if any(answers[k] not in ("correct", "false-alarm", "unverified") for k in CONTROLS):
        raise ValueError("invalid control grade")
    detected = sum(answers[k] != "missed" for k in DEFECTS)
    missing = sorted(k for k in CONTROLS if answers[k] == "unverified")

    def rate(n, total):
        return {"count": n, "total": total, "rate": n / total if total else None}

    return {
        "detection": rate(detected, len(DEFECTS)),
        "falseAlarms": rate(sum(answers[k] == "false-alarm" for k in CONTROLS), len(CONTROLS) - len(missing)),
        "localization": rate(sum(answers[k] == "located" for k in DEFECTS), detected),
        "unverifiedControls": missing,
    }


def check_capture(root):
    def groups(theme, width):
        report = json.loads((root / theme / "report.json").read_text())
        page = report["page"][str(width)]
        if page["viewport"][0] != width or page["pageOverflowX"] or not page["tiles"]:
            raise ValueError(f"invalid capture at {theme} {width}")
        return {group["name"]: group for group in page["peerGroups"]}

    for theme in ("light", "night"):
        for width in (390, 624, 1024):
            data = groups(theme, width)
            files = data["File actions"]
            a, b = files["members"]
            dx = a["width"] - b["width"]
            if not (dx > 0 and files["spread"]["right"] == 0 and
                    files["spread"]["left"] == files["spread"]["width"] == dx):
                raise ValueError("file actions must expose left drift and equal right edges")
            if data["Report actions"]["spread"]["left"] != (18 if width == 624 else 0):
                raise ValueError("responsive shift missing or applied at the wrong width")
            if data["Notification labels"]["spread"]["left"] != 4:
                raise ValueError("label offset missing")
            if data["Email edit"]["spread"] or data["Email edit"]["count"] != 1:
                raise ValueError("one control cannot establish alignment")
            if data["Team actions"]["spread"]["width"] or not data["Header actions"]["spread"]["width"]:
                raise ValueError("expected aligned column and variable inline widths")
            if (data["Notes"]["members"][-1]["color"] == "rgb(66, 81, 97)") != (theme == "night"):
                raise ValueError("wrong theme")
    auto = groups("default", 624)
    if not any(g["spread"]["left"] > 0 and g["spread"]["right"] == 0 for g in auto.values()):
        raise ValueError("automatic comparison missed the action column")


if __name__ == "__main__":
    check_capture(Path(sys.argv[1]))
    print("Capture checks passed")
    if len(sys.argv) == 3:
        print(json.dumps(score(json.loads(Path(sys.argv[2]).read_text())), indent=2))
