"""把这份仓库装成一个技能目录，数据一个字节都不动。

技能目录里有两样东西：代码，和 `data/` 里攒下来的判断。升级只该换前者。
脚本按这个分工办事——源目录里有什么就同步什么，`data/` 原样跳过，装之前
先把 `data/` 打包一份，装完把版本号和判断条数报出来。

    python -X utf8 scripts/install_skill.py --target ~/.claude/skills/intent-memory
    python -X utf8 scripts/install_skill.py --target <dir> --check    # 只报差异
    python -X utf8 scripts/install_skill.py --target <dir> --dry-run  # 只列会动哪些文件

`--check` 有差异时返回 1，可以直接挂进定时任务：装的那份落后了，脚本会响。
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

def packaged_root() -> Path | None:
    """pip 装出来的那份：只有 SKILL.md、references、templates，没有代码。"""
    import site
    import sysconfig

    bases = {sysconfig.get_path("data"), sys.prefix, sys.base_prefix}
    user_base = getattr(site, "USER_BASE", None) or getattr(site, "USER_BASE", None)
    if user_base:
        bases.add(user_base)
    for base in bases:
        if not base:
            continue
        candidate = Path(base) / "share" / "intent-memory" / "skill"
        if (candidate / "SKILL.md").exists():
            return candidate
    return None


def source_root() -> Path:
    clone = Path(__file__).resolve().parent.parent
    if (clone / "SKILL.md").exists():
        return clone
    return packaged_root() or clone


SOURCE = source_root()
PACKAGED = not (SOURCE / "scripts").exists()
CHECKOUT_MARKERS = ("SKILL.md",)
PRESERVED = {"data"}
SKIP = {
    ".git",
    ".github",
    ".launch",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "node_modules",
    ".claude",
    ".idea",
    ".vscode",
}


class NotACheckout(RuntimeError):
    """手里这份不是检出副本，装不成技能目录。"""


def tracked_files() -> list[Path] | None:
    """仓库里只认 git 跟踪的文件：发布出去的就是这些，剩下的是本地垃圾。

    只有 `SOURCE` 本身就是仓库根时才算数。轮子装出来的 `install_skill` 躺在
    `site-packages` 里，若它恰好在某个仓库的子目录下，`git ls-files` 会成功并
    给出别人的文件清单——那比失败更糟，所以先比仓库根。
    """
    try:
        top = subprocess.run(
            ["git", "-C", str(SOURCE), "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=False,
        )
        if top.returncode != 0:
            return None
        if Path(top.stdout.decode("utf-8", "replace").strip()).resolve() != SOURCE:
            return None
        result = subprocess.run(
            ["git", "-C", str(SOURCE), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    names = [name for name in result.stdout.decode("utf-8", "replace").split("\0") if name]
    if not names:
        return None
    return [Path(name) for name in names]


def source_files() -> list[Path]:
    tracked = tracked_files()
    if tracked is not None:
        return [
            path
            for path in tracked
            if not (set(path.parts[:-1]) & SKIP or set(path.parts[:-1]) & PRESERVED)
        ]
    missing = [marker for marker in CHECKOUT_MARKERS if not (SOURCE / marker).exists()]
    if missing:
        raise NotACheckout(SOURCE)
    files = []
    for path in sorted(SOURCE.rglob("*")):
        if not path.is_file():
            continue
        parts = set(path.relative_to(SOURCE).parts[:-1])
        if parts & SKIP or parts & PRESERVED:
            continue
        if path.name.endswith(".pyc") or path.name == ".DS_Store":
            continue
        files.append(path.relative_to(SOURCE))
    return files


def target_files(target: Path) -> list[Path]:
    files = []
    if not target.exists():
        return files
    for path in sorted(target.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(target)
        if set(relative.parts[:-1]) & SKIP or set(relative.parts[:-1]) & PRESERVED:
            continue
        if relative.parts[0] in PRESERVED:
            continue
        if path.name.endswith(".pyc") or path.name == ".DS_Store":
            continue
        files.append(relative)
    return files


def version_of(directory: Path) -> str:
    path = directory / "version.json"
    if not path.exists():
        return "unknown"
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("skill_version", "unknown")
    except (OSError, ValueError):
        return "unknown"


def rule_count(directory: Path) -> int:
    path = directory / "data" / "state.json"
    if not path.exists():
        return 0
    try:
        return len(json.loads(path.read_text(encoding="utf-8")).get("rules") or [])
    except (OSError, ValueError):
        return 0


def seed_data(target: Path) -> bool:
    """给全新目录建一个空 store，用的是目标里刚装好的那份 CLI。

    `data/` 在 PRESERVED 里、按设计跳过，所以全新目录装完是没有 store 的：
    第一条 `intent brief` 会以 `[Errno 2] ... data/state.json` 结束——装了个
    跑不起来的技能。而源目录、发布包、CI 的干净检出里都没有 `data/` 可复制
    （它在 .gitignore 里），所以这里不复制任何东西，直接跑目标自带的
    `scripts/intent.py init`：和用户装完手打一次是同一条路径。

    返回是否真的初始化了。已有 `data/state.json` 时一个字节都不碰。
    """
    if (target / "data" / "state.json").exists():
        return False
    script = target / "scripts" / "intent.py"
    if not script.exists():
        return False
    env = {key: value for key, value in os.environ.items() if key != "INTENT_HOME"}
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(script), "init"],
        cwd=str(target),
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"data/ 初始化失败：{(result.stderr or result.stdout).strip()[-800:]}")
    return True


def plan(target: Path) -> dict:
    wanted = set(source_files())
    have = set(target_files(target))
    changed = [path for path in sorted(wanted & have) if not filecmp.cmp(SOURCE / path, target / path, shallow=False)]
    removals = [] if PACKAGED else sorted(have - wanted)
    return {
        "add": sorted(wanted - have),
        "update": changed,
        "remove": removals,
        "same": len(wanted & have) - len(changed),
    }


def default_target() -> Path:
    """按宿主习惯挑一个：优先通用技能目录，其次各家自己的。"""
    for candidate in (".agents", ".claude", ".codex", ".cursor"):
        root = Path.home() / candidate / "skills"
        if root.is_dir():
            return root / "intent-memory"
    return Path.home() / ".agents" / "skills" / "intent-memory"


def backup(target: Path, label: str) -> Path | None:
    data = target / "data"
    if not data.exists():
        return None
    if not any(data.rglob("*")):
        return None
    home = Path.home() / ".intent-memory" / "skill-backups"
    home.mkdir(parents=True, exist_ok=True)
    archive = home / f"{label}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(data.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(target))
    return archive


def install(target: Path, changes: dict, dry_run: bool, force: bool) -> int:
    if target.exists() and any(target.iterdir()):
        if not (target / "SKILL.md").exists() and not force:
            print(f"{target} 里没有 SKILL.md，不像技能目录。确认是这里就加 --force。", file=sys.stderr)
            return 2
    if dry_run:
        report(changes, target, dry=True)
        return 0
    target.mkdir(parents=True, exist_ok=True)
    for relative in changes["add"] + changes["update"]:
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / relative, destination)
    for relative in changes["remove"]:
        (target / relative).unlink()
    prune_empty(target)
    seeded = seed_data(target)
    report(changes, target, dry=False, seeded=seeded)
    return 0


def prune_empty(target: Path) -> None:
    for path in sorted(target.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if not path.is_dir():
            continue
        relative = path.relative_to(target)
        if relative.parts[0] in PRESERVED or set(relative.parts) & SKIP:
            continue
        try:
            next(path.iterdir())
        except StopIteration:
            path.rmdir()


def report(changes: dict, target: Path, dry: bool, seeded: bool = False) -> None:
    verb = "会" if dry else "已"
    print(f"源 {version_of(SOURCE)}（{rule_count(SOURCE)} 条判断）→ 目标 {version_of(target)}（{rule_count(target)} 条判断）")
    print(f"{verb}新增 {len(changes['add'])}、更新 {len(changes['update'])}、删除 {len(changes['remove'])}，未变 {changes['same']}")
    for relative in changes["remove"]:
        print(f"  - {relative}")
    if seeded:
        print("data/ 已初始化（空的，0 条判断；不会覆盖已有数据）")
    elif PACKAGED:
        print("data/ 没动过：pip 装的这份只同步文档，判断留在你自己的库里")
    elif (target / "data" / "state.json").exists():
        print("data/ 没动过")
    else:
        print("data/ 会初始化（空的，0 条判断）" if dry else "data/ 未建（目标里没有 scripts/intent.py）")


def not_a_checkout_message(directory: Path) -> str:
    return (
        f"这里没有 SKILL.md，不是技能源目录：{directory}\n"
        "（以前这种情形会把整个 Python 环境的 site-packages 复制进技能目录，包括 pip。）\n"
        "pip 装的那份应当在 <前缀>/share/intent-memory/skill 下有文档；缺了就升级带文档的版本，"
        "或者从源码装一次：\n"
        "  git clone https://github.com/leongaooo/intent-memory\n"
        "  python -X utf8 intent-memory/scripts/install_skill.py --target <技能目录>"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        default=None,
        help="技能目录；不填就装到 ~/.agents/skills/intent-memory（或已存在的 .claude/.codex/.cursor）",
    )
    parser.add_argument("--check", action="store_true", help="不写文件，有差异返回 1")
    parser.add_argument("--dry-run", action="store_true", help="列一遍会动哪些文件")
    parser.add_argument("--force", action="store_true", help="目标不是技能目录也照装")
    parser.add_argument("--no-backup", action="store_true", help="跳过 data/ 打包（不推荐）")
    args = parser.parse_args(argv)

    target = (
        Path(args.target).expanduser().resolve() if args.target else default_target()
    )
    try:
        changes = plan(target)
    except NotACheckout as error:
        print(not_a_checkout_message(Path(error.args[0])), file=sys.stderr)
        return 2
    drift = len(changes["add"]) + len(changes["update"]) + len(changes["remove"])

    if args.check:
        report(changes, target, dry=True)
        return 1 if drift else 0

    if not args.no_backup:
        archive = backup(target, target.name)
        if archive:
            print(f"data/ 已备份到 {archive}")
    return install(target, changes, args.dry_run, args.force)


if __name__ == "__main__":
    raise SystemExit(main())
