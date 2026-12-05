# -*- coding: utf-8 -*-
"""Send a prompt and a package of SOLITON files to Gemini, and save the answer.

Usage:  python gemini_run.py <job> [--dry]
  <job> is the name of a prompt in prompts\\<job>.md with a file list in packages\\<job>_files.txt.
  --dry lists the files and sizes and sends nothing (no key needed).

The key is read from the environment variable GEMINI_API_KEY, or from the file
%USERPROFILE%\\gemini_key.txt. It is never written to any file or log by this script.
Only text files are sent (md, txt, csv, json, tsv, py, cmd). Nothing is changed in the SOLITON folder
except new files in GEMINI Soliton\\outputs and \\logs.
"""
import sys, os, json, glob, time, datetime, urllib.request, urllib.error

MODEL = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
API = "https://generativelanguage.googleapis.com/v1beta/models/%s:%s"
HERE = os.path.dirname(os.path.abspath(__file__))
def find_root():
    """The Soliton Hedge Fund folder: SOLITON_ROOT if set, else the OneDrive default, else two levels up."""
    for c in (os.environ.get("SOLITON_ROOT", ""),
              os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Soliton Hedge Fund"),
              os.path.abspath(os.path.join(HERE, "..", ".."))):
        if c and os.path.isdir(os.path.join(c, "SOLITON")):
            return c
    sys.exit("Cannot find the Soliton Hedge Fund folder. Set SOLITON_ROOT to its path.")
ROOT = find_root()
TEXT = {".md", ".txt", ".csv", ".json", ".tsv", ".py", ".cmd"}
MAX_FILE = 700_000        # characters per file; larger files are cut and marked
MAX_TOTAL = 2_800_000     # characters for the whole package (about 700k tokens)

def key():
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if not k:
        p = os.path.join(os.path.expanduser("~"), "gemini_key.txt")
        if os.path.exists(p):
            k = open(p, encoding="utf-8-sig").read().strip()
    if not k:
        sys.exit("No key found. Put it in %USERPROFILE%\\gemini_key.txt (one line) and run again.")
    return k

def call(method, body, k, timeout=3600):
    req = urllib.request.Request(API % (MODEL, method), data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": k})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        sys.exit("Gemini returned HTTP %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:1500]))

def package(job):
    rows, parts, total = [], [], 0
    lst = os.path.join(HERE, "packages", job + "_files.txt")
    for line in open(lst, encoding="utf-8-sig"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        role, _, pat = line.partition("|")
        role, pat = role.strip(), pat.strip()
        base = HERE if pat.startswith("repo:") else ROOT          # "repo:" paths are inside this repository
        pat = pat[5:] if pat.startswith("repo:") else pat
        hits = sorted(glob.glob(os.path.join(base, pat), recursive=True))
        hits = [h for h in hits if os.path.isfile(h) and os.path.splitext(h)[1].lower() in TEXT]
        if not hits:
            rows.append((pat, role, 0, "NOT FOUND"))
            continue
        for h in hits:
            rel = os.path.relpath(h, base)
            try:
                t = open(h, encoding="utf-8", errors="replace").read()
            except Exception as e:
                rows.append((rel, role, 0, "UNREADABLE: %s" % e)); continue
            note = "sent"
            if len(t) > MAX_FILE:
                t = t[:MAX_FILE] + "\n[CUT HERE: file longer than the limit]\n"; note = "sent, cut"
            if total + len(t) > MAX_TOTAL:
                rows.append((rel, role, len(t), "LEFT OUT: package limit reached")); continue
            total += len(t)
            parts.append('<file path="%s" role="%s">\n%s\n</file>' % (rel, role, t))
            rows.append((rel, role, len(t), note))
    return rows, parts, total

def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    job, dry = sys.argv[1], "--dry" in sys.argv
    header = open(os.path.join(HERE, "prompts", "shared_header.md"), encoding="utf-8").read()
    prompt = open(os.path.join(HERE, "prompts", job + ".md"), encoding="utf-8").read()
    rows, parts, total = package(job)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    manifest = ["# Files in the package for job %s (%s)" % (job, stamp), "",
                "| File | Role | Characters | Status |", "|---|---|---|---|"]
    manifest += ["| %s | %s | %s | %s |" % r for r in rows]
    manifest += ["", "Total characters sent: %s (about %s tokens)" % (total, total // 4)]
    mpath = os.path.join(HERE, "outputs", "%s_%s_manifest.md" % (job, stamp))
    open(mpath, "w", encoding="utf-8").write("\n".join(manifest))
    print("\n".join(manifest[-1:])); print("Manifest:", mpath)
    for r in rows:
        if r[3] != "sent": print("  note:", r[0], "->", r[3])
    if dry:
        print("Dry run: nothing sent."); return
    k = key()
    listing = "\n".join("- %s (%s; %s)" % (r[0], r[1], r[3]) for r in rows)
    text = (header + "\n\n# Files provided\n\nThe files below are everything you have. "
            "Status of each requested file:\n" + listing + "\n\n" + "\n\n".join(parts) + "\n\n# Task\n\n" + prompt)
    body = {"contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"maxOutputTokens": 65536}}
    n = call("countTokens", {"generateContentRequest": dict(body, model="models/" + MODEL)}, k, 300)
    print("Input tokens counted by Gemini:", n.get("totalTokens"))
    print("Sending to %s. This can take several minutes..." % MODEL)
    t0 = time.time(); out = call("generateContent", body, k)
    cand = (out.get("candidates") or [{}])[0]
    answer = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought"))
    usage = out.get("usageMetadata", {})
    head = ("<!-- job %s | model %s | %s | input tokens %s | output tokens %s | finish %s | %.0f s -->\n\n"
            % (job, out.get("modelVersion", MODEL), stamp, usage.get("promptTokenCount"),
               usage.get("candidatesTokenCount"), cand.get("finishReason"), time.time() - t0))
    opath = os.path.join(HERE, "outputs", "%s_%s_answer.md" % (job, stamp))
    open(opath, "w", encoding="utf-8").write(head + answer)
    open(os.path.join(HERE, "outputs", "%s_latest.md" % job), "w", encoding="utf-8").write(head + answer)
    open(os.path.join(HERE, "logs", "%s_%s_usage.json" % (job, stamp)), "w", encoding="utf-8").write(
        json.dumps({"usage": usage, "finishReason": cand.get("finishReason"), "model": out.get("modelVersion")}, indent=2))
    print("Answer saved:", opath, "| finish:", cand.get("finishReason"), "| characters:", len(answer))
    if not answer:
        print("No text came back. Raw response start:", json.dumps(out)[:800])

if __name__ == "__main__":
    main()
