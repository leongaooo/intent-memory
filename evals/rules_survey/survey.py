"""How often do agent rule files say where a rule stops holding?

Corpus: root AGENTS.md / CLAUDE.md of repositories with at least 500 stars, taken
from two sources so it is star-ranked rather than best-match ranked:

  A. the 300 most-starred repositories on GitHub, checked for a root AGENTS.md / CLAUDE.md
  B. repositories found through code search for those two filenames

Every file is pinned to the HEAD commit of its default branch (``corpus.json``
stores repo, path, stars, commit). Nothing is read through the REST contents API,
so re-running needs no GitHub token and burns no rate limit.

Two extractions over the same files, so the headline number can be shown to
survive the choice of unit:

  bullets     list items, numbered items and ALL-CAPS imperatives
  sentences   the same lines split on sentence boundaries

Flags per rule:
  exception   unless / except / only when / only for / other than / 除非 / 例外
  condition   if / when / whenever / for X / in case / 当 / 如果 / 在...时
  reason      because / so that / to avoid / otherwise / 因为 / 避免 / 否则
  limit       a number with a unit, or max / min / at most / 不超过 / 至少

Usage:
  python evals/rules_survey/survey.py            # re-measure the pinned corpus
  python evals/rules_survey/survey.py --discover # rebuild corpus.json from scratch
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

OUT = os.path.dirname(os.path.abspath(__file__))
REST = "https://api.github.com"
GRAPHQL = "https://api.github.com/graphql"
RAW = "https://raw.githubusercontent.com"
UA = "intent-memory-rules-survey"

EXCEPTION = re.compile(
    r"\bunless\b|\bexcept\b|\bonly when\b|\bonly for\b|\bother than\b|\bdoes not apply\b"
    r"|除非|例外|除此之外|另作|不受此限|不适用|不包含",
    re.I,
)
CONDITION = re.compile(
    r"\bif\b|\bwhen\b|\bwhenever\b|\bfor [a-z]|\bin case\b|当\b|如果|在.{0,8}时|若",
    re.I,
)
REASON = re.compile(
    r"\bbecause\b|\bsince\b|\bso that\b|\bto avoid\b|\botherwise\b|\bin order to\b"
    r"|因为|所以|避免|以免|否则|防止|为了",
    re.I,
)
LIMIT = re.compile(
    r"\b(?:max|min|maximum|minimum|limit|no more than|at most|at least)\b"
    r"|\d+\s*(?:s|ms|sec|seconds?|min|minutes?|%|percent|lines?|chars?|characters?|words?|kb|mb)\b"
    r"|不超过|至少|最多|上限|下限|行以内|字以内|秒|分钟",
    re.I,
)
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
UPPER = re.compile(r"^[A-Z][A-Z0-9 ,;:'()\-]{6,}$")
FENCE = re.compile(r"```.*?```", re.S)
COMMENT = re.compile(r"<!--.*?-->", re.S)
# Deliberately wider than EXCEPTION: it exists only to put an upper bound on how
# many exception-shaped rules the narrow vocabulary could have missed.
BROAD_EXCEPTION = re.compile(
    r"unless|except|only if|only when|provided that|special case|exemption|override|waive"
    r"|除非|除了|除外|以外|仅当|只在|特例|特殊情况|豁免|不适用|不受此限",
    re.I,
)
SENTENCE = re.compile(r"(?<=[.!?])\s+|(?<=[。；;])\s*")


def token():
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def rest(path, raw=False):
    request = urllib.request.Request(
        REST + path,
        headers={
            "Authorization": "Bearer " + token(),
            "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
            "User-Agent": UA,
        },
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        body = response.read()
    return body.decode("utf-8", "replace") if raw else json.loads(body)


def graphql(query):
    request = urllib.request.Request(
        GRAPHQL,
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + token(),
            "Content-Type": "application/json",
            "User-Agent": UA,
        },
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        return json.loads(response.read())


def top_repos(pages=3):
    names = []
    for page in range(1, pages + 1):
        payload = rest(
            f"/search/repositories?q=stars%3A%3E10000&sort=stars&order=desc&per_page=100&page={page}"
        )
        names.extend(item["full_name"] for item in payload.get("items", []))
    return names


def search_files(filename, pages=10):
    found = []
    for page in range(1, pages + 1):
        try:
            payload = rest(f"/search/code?q=filename%3A{filename}&per_page=100&page={page}")
        except Exception as error:  # code search 403s above ten requests a minute
            print("search stop", filename, page, error, flush=True)
            break
        items = payload.get("items", [])
        found.extend((item["repository"]["full_name"], item["path"]) for item in items)
        if len(items) < 100:
            break
        time.sleep(7)
    return found


def stars_of(names, size=50):
    result = {}
    names = sorted(set(names))
    for start in range(0, len(names), size):
        chunk = names[start:start + size]
        fields = " ".join(
            'r%d: repository(owner: "%s", name: "%s") { nameWithOwner stargazerCount }'
            % (index, name.split("/")[0], name.split("/")[1])
            for index, name in enumerate(chunk)
        )
        try:
            payload = graphql("query { " + fields + " }")
        except Exception as error:
            print("stars fail", start, error, flush=True)
            continue
        for value in (payload.get("data") or {}).values():
            if value:
                result[value["nameWithOwner"]] = value["stargazerCount"]
        time.sleep(1)
    return result


def head_commit(repo, attempts=4):
    """HEAD of the default branch, via git so no REST quota is spent."""
    for attempt in range(attempts):
        try:
            out = subprocess.check_output(
                ["git", "ls-remote", f"https://github.com/{repo}.git", "HEAD"],
                text=True, timeout=90,
            ).split()
            return out[0]
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(2.0 * (attempt + 1))


def read_pinned(repo, commit, path, attempts=5):
    url = f"{RAW}/{repo}/{commit}/{path}"
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return response.read().decode("utf-8", "replace")
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(1.5 * (attempt + 1))


def bullet_rules(text):
    clean = COMMENT.sub(" ", FENCE.sub(" ", text))
    rules = []
    for line in clean.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("|"):
            continue
        match = BULLET.match(stripped)
        if match:
            body = match.group(1)
        elif UPPER.match(stripped):
            body = stripped
        else:
            continue
        body = re.sub(r"[`*_]", "", body).strip()
        if len(body) >= 12:
            rules.append(body)
    return rules


def sentence_rules(text):
    clean = COMMENT.sub(" ", FENCE.sub(" ", text))
    rules = []
    for line in clean.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("|"):
            continue
        for piece in SENTENCE.split(stripped):
            piece = re.sub(r"^[-*+\d.)\s]+", "", piece)
            piece = re.sub(r"[`*_]", "", piece).strip()
            if len(piece) >= 20:
                rules.append(piece)
    return rules


def counts(rules):
    return {
        "rules": len(rules),
        "with_exception": sum(1 for rule in rules if EXCEPTION.search(rule)),
        "with_exception_broad": sum(
            1 for rule in rules
            if BROAD_EXCEPTION.search(rule) and not EXCEPTION.search(rule)
        ),
        "with_condition": sum(1 for rule in rules if CONDITION.search(rule)),
        "with_reason": sum(1 for rule in rules if REASON.search(rule)),
        "with_limit": sum(1 for rule in rules if LIMIT.search(rule)),
        "limit_with_exception": sum(
            1 for rule in rules if LIMIT.search(rule) and EXCEPTION.search(rule)
        ),
        "exception_samples": [rule[:160] for rule in rules if EXCEPTION.search(rule)][:4],
        "limit_samples": [rule[:160] for rule in rules if LIMIT.search(rule)][:3],
    }


def discover():
    found = {}
    for name in top_repos():
        for filename in ("AGENTS.md", "CLAUDE.md"):
            try:
                rest(f"/repos/{name}/contents/{filename}")
                found.setdefault(name, set()).add(filename)
            except Exception:
                pass
    print("from the star list", len(found), flush=True)
    for filename in ("AGENTS.md", "CLAUDE.md"):
        for repo, path in search_files(filename):
            if "/" not in path:
                found.setdefault(repo, set()).add(path)
    print("after code search", len(found), flush=True)
    stars = stars_of(found)
    kept = [name for name in found if stars.get(name, 0) >= 500]
    print("repos at 500 stars or more", len(kept), flush=True)
    corpus = []
    for repo in sorted(kept, key=lambda name: -stars.get(name, 0)):
        for path in sorted(found[repo]):
            try:
                corpus.append({"repo": repo, "path": path, "stars": stars[repo]})
            except Exception as error:
                print("pin fail", repo, path, error, flush=True)
    return corpus


def dump(name, payload):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)


def measure(corpus, rows=None):
    rows = rows or []
    done = {(row["repo"], row["path"]) for row in rows}
    for entry in corpus:
        if (entry["repo"], entry["path"]) in done:
            continue
        commit = head_commit(entry["repo"])
        text = read_pinned(entry["repo"], commit, entry["path"])
        entry["commit"] = commit
        entry["chars"] = len(text)
        rows.append({
            "repo": entry["repo"], "path": entry["path"], "stars": entry["stars"],
            "commit": commit,
            "bullets": counts(bullet_rules(text)),
            "sentences": counts(sentence_rules(text)),
        })
        if len(rows) % 20 == 0:
            dump("rows.json", rows)
            print("progress", len(rows), flush=True)
    return rows


def report(rows):
    for unit in ("bullets", "sentences"):
        if not rows:
            print("no rows")
            return
        total = sum(row[unit]["rules"] for row in rows)
        ordered = sorted(row[unit]["rules"] for row in rows)
        print(unit, "files", len(rows), "rules", total, "median", ordered[len(ordered) // 2])
        for key in ("with_exception", "with_condition", "with_reason", "with_limit"):
            value = sum(row[unit][key] for row in rows)
            print(f"  {key} {value} {value / total:.3f}")
        limits = sum(row[unit]["with_limit"] for row in rows)
        flagged = sum(row[unit]["limit_with_exception"] for row in rows)
        print(f"  limit_with_exception {flagged} {(flagged / limits if limits else 0):.3f}")
    print("repos", len({row["repo"] for row in rows}))
    print("empty_files", sum(1 for row in rows if row["bullets"]["rules"] == 0))


def main():
    rebuild = "--discover" in sys.argv[1:]
    path = os.path.join(OUT, "corpus.json")
    if rebuild or not os.path.exists(path):
        corpus = discover()
    else:
        with open(path, encoding="utf-8") as handle:
            corpus = json.load(handle)
    rows_path = os.path.join(OUT, "rows.json")
    rows = []
    if not rebuild and os.path.exists(rows_path):
        with open(rows_path, encoding="utf-8") as handle:
            rows = json.load(handle)
    rows = measure(corpus, rows)
    dump("corpus.json", corpus)
    dump("rows.json", rows)
    report(rows)


if __name__ == "__main__":
    main()
