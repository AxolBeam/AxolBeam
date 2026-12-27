"""Classify untrusted issue text as data. No automatic closure or code changes."""
import json
import os
import re
import subprocess
from pathlib import Path

AREAS = {
    "connection": ("usb", "wifi", "wlan", "raspberry", "disconnect", "verbindung"),
    "camera": ("kamera", "camera", "scan", "overlay", "kalibrier", "calibrat"),
    "files": ("svg", "pdf", "import", "dxf", "export"),
    "focus": ("focus", "fokus", "taststift", "probe", "z-axis", "z-achse"),
    "ui": ("layout", "button", "dialog", "übersetzung", "translation"),
}
MODULES = {"connection":"remote/driver.py, gui/glas_connect.py", "camera":"gui/camera_panel.py",
           "files":"core", "focus":"gui/setup_wizard_ui.py", "ui":"gui, lang"}


def classify(issue, others):
    title = issue["title"].lower()
    body = (issue.get("body") or "").lower()
    text = title + "\n" + body
    kind = "device" if title.startswith("[device]") else "idea" if title.startswith("[idea]") else "bug"
    labels = [kind] + [key for key, words in AREAS.items() if any(word in text for word in words)]
    if re.search(r"stop|not-aus|unexpected motion|ungewollt|unerwartet|beam on|strahl|safety|sicherheit|fire", text):
        labels.append("safety-review")
    if kind == "bug" and (not re.search(r"\d+\.\d+\.\d+",body) or len(body.strip()) < 95
                          or "_no response_" in body.split("### redacted")[0]):
        labels.append("needs-details")
    def terms(row):
        return set(re.findall(r"\w{4,}", row["title"].lower())) - {"beta", "device", "idea", "axolbeam"}
    a = terms(issue)
    related = []
    for row in others:
        if row["number"] == issue["number"] or "pull_request" in row:
            continue
        b = terms(row)
        if len(a & b) >= 2 and len(a & b) / len(a | b) >= .6:
            related.append(int(row["number"]))
    return labels, related[:3]


def main():
    issue = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))["issue"]
    number = int(issue["number"])
    def gh(*args):
        return subprocess.check_output(["gh","api",*args], encoding="utf-8")
    root = "repos/" + os.environ["GITHUB_REPOSITORY"] + "/issues"
    others = json.loads(gh(root+"?state=all&per_page=100"))
    labels, related = classify(issue, others)
    gh(root+f"/{number}/labels", "-X", "POST", *(arg for lab in labels for arg in ("-f","labels[]="+lab)))
    summary = [f"#{number} · " + ", ".join(labels)]
    summary.extend("laserwerk/" + MODULES[k] for k in labels if k in MODULES)
    if related:
        summary.append("Similar titles / Ähnliche Titel · " + ", ".join(f"#{n}" for n in related))
    if "needs-details" in labels:
        summary.append("Check version and reproduction steps / Version und Schritte prüfen")
    if "safety-review" in labels:
        summary.append("Priority review · do not ask for a repeat / Vorrangig prüfen, keine Wiederholung verlangen.")
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
        f.write("\n\n".join(summary)+"\n")


if __name__ == "__main__":
    main()
