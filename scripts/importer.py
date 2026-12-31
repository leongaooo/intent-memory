"""从已有的规则文件里抽出候选判断：只解析文本，不判断真假、不写库。

设计边界：
- 不改原文。抽出来的是**结论句**，理由、条件、例外要人补——这正是本工具
  存在的理由：老规矩只写了结论，下次就容易被套到不适用的地方。
- 不做语义理解。命中靠模态词与结构（标题路径 + 列表/段落行），抽错了下一
  步会被人逐条否掉，代价可控。
"""

from __future__ import annotations

from pathlib import Path
import re

DEFAULT_NAMES = (
    "CLAUDE.md",
    "AGENTS.md",
    "GEMINI.md",
    ".cursorrules",
    ".github/copilot-instructions.md",
    "instructions.md",
)
DEFAULT_DIRS = (".cursor/rules", ".github/instructions")
# 目录名本身就是约定（.cursor/rules、.github/instructions）时，显式把这一层当规则目录扫：
# `intent init` 在 .cursor/rules 旁边打的 `--from .cursor/rules` 就是这种。
RULE_DIR_NAMES = ("rules", "instructions")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "data", "build", "dist"}
SUFFIXES = {".md", ".mdc", ".txt"}
# 约定文件名按大小写不敏感比对（`claude.md` 也算），和 `--from` 那侧的识别口径一致；
# 带目录的那条（`.github/copilot-instructions.md`）另取末段，否则显式 `--from
# .github/copilot-instructions.md` 会被当成不认识的后缀。
DEFAULT_NAME_SET = {name.lower() for name in DEFAULT_NAMES} | {
    Path(name).name.lower() for name in DEFAULT_NAMES
}
MAX_BYTES = 512 * 1024
MIN_CHARS = 6
MAX_CHARS = 300

# 只收“像规矩”的行：带强制或禁止语气的模态词。宁少不多。
MARKERS = re.compile(
    r"("
    r"必须|务必|不要|不得|不能|禁止|严禁|一律|统一|永远|从不|一概"
    r"|优先(?:用|选|考虑|走)?|只(?:用|能|可|报|给|支持|准)|只按|仅(?:用|限|在)"
    r"|先[\s\S]{0,24}?再|默认(?:用|走|不)?"
    r"|\b(?:must|never|always|avoid|prefer|required|mandatory|instead of|do not|don't)\b"
    r")",
    re.IGNORECASE,
)
BULLET = re.compile(r"^\s{0,8}(?:[-*+]|\d{1,2}[.)])\s+(.*\S)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_WRAP = re.compile(r"[`*_]{1,3}")


def strip_frontmatter(text: str) -> tuple[str, int]:
    """YAML frontmatter 不算正文；返回正文和它占掉的行数。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() not in {"---", "+++"}:
        return text, 0
    fence = lines[0].strip()
    for index in range(1, len(lines)):
        if lines[index].strip() == fence:
            return "\n".join(lines[index + 1 :]), index + 1
    return text, 0


def normalize(statement: str) -> str:
    """去掉包裹符号和标点，只用于本地去重，不回写原文。"""
    bare = INLINE_WRAP.sub("", statement)
    return re.sub(r"[\s\W_]+", "", bare.lower())


def looks_like_rule(line: str) -> bool:
    body = line.strip()
    if not (MIN_CHARS <= len(body) <= MAX_CHARS):
        return False
    if body.startswith(("|", "<!--", ">", "//")):
        return False
    return bool(MARKERS.search(body))


def scan_text(text: str, source: str, offset: int = 0) -> dict:
    """按标题路径切块，返回候选判断与统计；行号按原文件算。"""
    body, skipped = strip_frontmatter(text)
    offset += skipped
    stack: list[tuple[int, str]] = []
    candidates: list[dict] = []
    seen: dict[str, int] = {}
    duplicates = 0
    in_fence = False
    total = 0
    for index, raw in enumerate(body.splitlines(), start=1):
        line_no = index + offset
        if FENCE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = HEADING.match(raw)
        if heading:
            level = len(heading.group(1))
            stack = [(lvl, title) for lvl, title in stack if lvl < level]
            stack.append((level, INLINE_WRAP.sub("", heading.group(2)).strip()))
            continue
        bullet = BULLET.match(raw)
        statement = (bullet.group(1) if bullet else raw).strip()
        if not looks_like_rule(statement):
            continue
        total += 1
        key = normalize(statement)
        if not key:
            continue
        if key in seen:
            duplicates += 1
            continue
        seen[key] = line_no
        candidates.append(
            {
                "statement": INLINE_WRAP.sub("", statement).strip(),
                "heading": " > ".join(title for _, title in stack),
                "source": f"{source}:{line_no}",
            }
        )
    return {
        "candidates": candidates,
        "matched_lines": total,
        "repeated_lines": duplicates,
    }


def collect_files(paths: list[Path]) -> tuple[list[Path], list[str]]:
    """展开文件和目录；目录只按已知约定找规则文件，不扫整个仓库。"""
    files: list[Path] = []
    missing: list[str] = []
    for path in paths:
        if path.is_dir():
            for name in DEFAULT_NAMES:
                direct = path / name
                if direct.is_file():
                    files.append(direct)
            for name in DEFAULT_DIRS:
                base = path / name
                if base.is_dir():
                    for found in sorted(base.rglob("*")):
                        if found.is_file() and found.suffix in SUFFIXES:
                            files.append(found)
            if path.name.lower() in RULE_DIR_NAMES:
                # 给的就是规则目录本身，不再往下找同名子目录。
                for found in sorted(path.rglob("*")):
                    if found.is_file() and found.suffix in SUFFIXES:
                        files.append(found)
        elif path.is_file():
            files.append(path)
        else:
            missing.append(str(path))
    unique: list[Path] = []
    for path in files:
        resolved = path.resolve()
        if all(resolved != kept.resolve() for kept in unique):
            unique.append(resolved)
    if not unique and not missing:
        for name in DEFAULT_NAMES:
            direct = Path.cwd() / name
            if direct.is_file():
                unique.append(direct.resolve())
    return unique, missing


def scan_paths(paths: list[Path], cwd: Path | None = None) -> dict:
    """扫描若干文件或目录，返回扁平候选列表；顺序稳定，index 从 1 起。"""
    cwd = cwd or Path.cwd()
    files, missing = collect_files(paths)
    scanned: list[dict] = []
    report: list[dict] = []
    candidates: list[dict] = []
    for path in files:
        label = _label(path, cwd)
        # 显式给的文件本来照读，但 `--from main.go` 这种拿 .go/.ipynb 来扫的，
        # 读出来必然是 0 候选，输出却像「读了，只是你的文件里没规矩」——人照着
        # 那句去改自己的 .go，改一百遍也不会变，因为这工具从头只读 .md/.mdc/.txt。
        # 没后缀的（`--from notes`）和约定的那几个文件名照旧放行。
        if (
            path.suffix
            and path.suffix.lower() not in SUFFIXES
            and path.name.lower() not in DEFAULT_NAME_SET
        ):
            report.append(
                {
                    "path": label,
                    "skipped": "unsupported_suffix",
                    "suffix": path.suffix.lower(),
                }
            )
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                report.append({"path": label, "skipped": "too_large"})
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            report.append({"path": label, "skipped": str(error)})
            continue
        result = scan_text(text, label)
        if any(item["path"] == label for item in scanned):
            continue
        scanned.append({"path": label, "bytes": len(text.encode("utf-8"))})
        report.append(
            {
                "path": label,
                "candidates": len(result["candidates"]),
                "matched_lines": result["matched_lines"],
                "repeated_lines": result["repeated_lines"],
            }
        )
        candidates.extend(result["candidates"])
    for index, item in enumerate(candidates, start=1):
        item["index"] = index
        item["duplicate_of"] = None
        item["accept"] = False
        item["reason"] = ""
        item["conditions"] = []
        item["exclusions"] = []
    return {
        "files": report,
        "missing": missing,
        "candidates": candidates,
    }


def _label(path: Path, cwd: Path) -> str:
    try:
        return str(path.relative_to(cwd)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")
