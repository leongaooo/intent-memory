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
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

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


def tracked_files() -> list[Path] | None:
    """仓库里只认 git 跟踪的文件：发布出去的就是这些，剩下的是本地垃圾。"""
    try:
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
    return [Path(name) for name in names]


def source_files() -> list[Path]:
    tracked = tracked_files()
    if tracked is not None:
        return [
            path
            for path in tracked
            if not (set(path.parts[:-1]) & SKIP or set(path.parts[:-1]) & PRESERVED)
        ]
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
        return "未知"
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("skill_version", "未知")
    except (OSError, ValueError):
        return "未知"


def rule_count(directory: Path) -> int:
    path = directory / "data" / "state.json"
    if not path.exists():
        return 0
    try:
        return len(json.loads(path.read_text(encoding="utf-8")).get("rules") or [])
    except (OSError, ValueError):
        return 0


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


def skill_name(directory: Path) -> str | None:
    """SKILL.md 开头 front matter 里的 `name`。

    目录名会变（这个技能就从 `personal-intent` 改成了 `intent-memory`），
    `name` 不变。判"两份是不是同一个技能"要看它，不能看目录名。
    """
    path = directory / "SKILL.md"
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # 只认独占一行的分隔符和唯一的顶层 name，不能把正文、缩进的示例或
    # metadata.name 当成删除另一个目录的依据。
    lines = iter(text.splitlines())
    if next(lines, "").rstrip() != "---":
        return None
    name = None
    for line in lines:
        if line.rstrip() == "---":
            return name
        key, separator, value = line.partition(":")
        if separator and key.rstrip() == "name":
            if name is not None:
                return None
            name = value.strip()
            if len(name) >= 2 and name[0] in ("'", '"') and name[-1] == name[0]:
                name = name[1:-1]
            if not name:
                return None
    return None


def real(path: Path) -> Path:
    """真实路径。技能根目录常是软链接（~/.agents/skills -> 另一处），
    同一个目录会有两个名字，按名字比会把自己判成旧副本。"""
    import os

    return Path(os.path.realpath(path))


def linked(path: Path) -> bool:
    """目录软链接或 Windows 目录联接点：两种都只是别名，不能当副本删。"""
    import os

    if path.is_symlink():
        return True
    is_junction = getattr(os.path, "isjunction", None)
    return bool(is_junction and is_junction(path))


def stale_copies(target: Path) -> list[Path]:
    """同一个技能根目录下，换目录名之前留下的旧副本：name 一样、路径不一样。

    AI 宿主是按目录扫技能的，读到旧的那份就按旧说明办事——新装的那份白装。
    这件事必须说出来，但不该悄悄删别人的目录，所以默认只报、`--remove-stale` 才清。

    比对一律走真实路径：技能根是软链接时（#68），按字面路径比会把刚装的那份
    认成「另有一个同名的」，`--remove-stale` 就把唯一在用的那份删了。
    """
    name = skill_name(SOURCE)
    if not name:
        return []
    root = target.parent
    if not root.is_dir():
        return []
    # 默认目标的上级目录也可能是软链接（#68）。一律先解析再比：
    # 那一份既可能在 target 里，也可能在安装脚本自己的源码目录里。
    active = real(target)
    source = real(SOURCE)
    found = []
    try:
        children = sorted(root.iterdir())
    except OSError:
        # 连目录都读不了：这一趟就当没看见，装技能本身不该因此失败。
        return []
    for candidate in children:
        try:
            if not candidate.is_dir():
                continue
            resolved = real(candidate)
            if (
                resolved == active
                or active.is_relative_to(resolved)
                or source.is_relative_to(resolved)
            ):
                continue
            if (candidate / "SKILL.md").exists() and skill_name(candidate) == name:
                found.append(candidate)
        except OSError:
            # 兄弟目录里常有别人的、权限不够的（`/tmp` 下尤其多）。这里只是「顺带
            # 看一眼有没有旧副本」，查不动就当它不是——不能让一次检查把安装变成
            # 一段 PermissionError 的 traceback（`--check` 也一样）。
            continue
    return found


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


def install(
    target: Path,
    changes: dict,
    dry_run: bool,
    force: bool,
    stale: list[Path] | None = None,
    remove_stale: bool = False,
) -> int:
    created = not target.exists()
    if target.exists() and any(target.iterdir()):
        if not (target / "SKILL.md").exists() and not force:
            print(f"{target} 里没有 SKILL.md，不像技能目录。确认是这里就加 --force。", file=sys.stderr)
            return 2
    stale = stale or []
    if dry_run:
        report(changes, target, dry=True, stale=stale, remove_stale=remove_stale, created=created)
        return 0
    target.mkdir(parents=True, exist_ok=True)
    for relative in changes["add"] + changes["update"]:
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / relative, destination)
    for relative in changes["remove"]:
        (target / relative).unlink()
    prune_empty(target)
    report(changes, target, dry=False, stale=stale, remove_stale=remove_stale, created=created)
    if stale and remove_stale:
        for copy in stale:
            # 软链接、Windows 的目录联接点都只是别名：删它就等于删别人那份。
            # 不打包、不动目标，报出路径让人自己确认。
            if linked(copy):
                print(f"未清理 {copy}：这是目录软链接或联接点，请手动确认。", file=sys.stderr)
                return 2
            try:
                # 旧副本里可能攒着判断，删之前先按它自己的名字打包一份。
                archive = backup(copy, copy.name)
                if archive:
                    print(f"data/ 已备份到 {archive}")
                shutil.rmtree(copy)
            except OSError as exc:
                print(f"清理旧副本 {copy} 失败：{exc}", file=sys.stderr)
                return 2
            print(f"已清掉旧副本 {copy}")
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


def report(
    changes: dict,
    target: Path,
    dry: bool,
    stale: list[Path] | tuple[Path, ...] = (),
    remove_stale: bool = False,
    created: bool = False,
) -> None:
    verb = "会" if dry else "已"
    print(f"源 {version_of(SOURCE)}（{rule_count(SOURCE)} 条判断）→ 目标 {version_of(target)}（{rule_count(target)} 条判断）")
    if created:
        # 路径写错一个字母也会"成功"：不点一句，人以为那是原来就有的技能目录。
        if dry:
            print("目标还没建：这次只比差异，不建目录。要装就去掉 --check / --dry-run。")
        else:
            print("目标原来不存在，按技能目录新建了它（上面那行「目标」是装完才读到的版本）。")
    print(f"{verb}新增 {len(changes['add'])}、更新 {len(changes['update'])}、删除 {len(changes['remove'])}，未变 {changes['same']}")
    for relative in changes["remove"]:
        print(f"  - {relative}")
    if PACKAGED:
        print("从 pip 包安装：只同步文档（SKILL.md / references / templates），不删已有代码文件")
    print("data/ 没动过" if not dry else "data/ 不会动")
    if stale:
        print(f"同一目录下还有 {len(stale)} 份同名技能（换了目录名之后留下的旧副本）：")
        for copy in stale:
            print(f"  - {copy}（{version_of(copy)}）")
        print("  AI 宿主按目录扫技能，可能先读到旧的那份、按旧说明办事。")
        if remove_stale:
            print("  将尝试清理旧副本（各自的 data/ 先打包一份，目录软链接需手动确认）")
        else:
            print("  确认是本技能留下的旧副本，就加 --remove-stale 让这次一并清掉，或手动删掉那个目录")


def store_candidates() -> list[Path]:
    """这个文件被 intent.py 调起来时，库只看两处：INTENT_HOME，其次 ~/.intent-memory。

    不从源码跑就够用了；装完能不能立刻查，取决于这两处里有没有 data/state.json。
    """
    import os

    env = os.environ.get("INTENT_HOME")
    return [Path(env).expanduser()] if env else [Path.home() / ".intent-memory"]


def next_step() -> None:
    """装完说一句下一步：只有文档没有库时，第一条 brief 会直接报「这个库还没建」。"""
    for candidate in store_candidates():
        if (candidate / "data/state.json").exists():
            return
    target = store_candidates()[0]
    print(f"下一步：intent init（库会建在 {target}）。")
    print("  建完登记一个项目就能查：intent project --name 我的仓库 --workspace .")
    print("  然后：intent brief --project <项目 id> --query \"<这次要做什么>\"")


def main(argv: list[str] | None = None) -> int:
    try:
        from .argparse_zh import ChineseArgumentParser
    except ImportError:
        from argparse_zh import ChineseArgumentParser
    parser = ChineseArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        default=None,
        help="技能目录；不填就装到 ~/.agents/skills/intent-memory（或已存在的 .claude/.codex/.cursor）",
    )
    parser.add_argument("--check", action="store_true", help="不写文件，有差异返回 1")
    parser.add_argument("--dry-run", action="store_true", help="列一遍会动哪些文件")
    parser.add_argument("--force", action="store_true", help="目标不是技能目录也照装")
    parser.add_argument(
        "--remove-stale",
        action="store_true",
        help="把同一目录下换了名字之前留下的同名旧副本一并清掉（各自的 data/ 先打包一份）",
    )
    parser.add_argument("--no-backup", action="store_true", help="跳过 data/ 打包（不推荐）")
    args = parser.parse_args(argv)

    # `--target ""` 不是「没填」：`if args.target` 会把空串判成没填，直接装进默认位置；
    # `--target "   "` 更糟，`Path("   ")` 会被折成当前目录下一个名字是空格的文件夾，
    # 技能装进去，AI 宿主按目录扫技能时不会去那儿找。两种都得在动手前拦下来说清楚。
    if args.target is not None and not args.target.strip():
        print(
            "--target 后面是空的：这一格要的是一个技能目录。\n"
            f"  空着会被当成没填，直接装到默认位置（{default_target()}）——你以为指了别处，其实写进了自己的技能目录。\n"
            "  只打空格更糟：它会被折成当前目录下的一个位置（POSIX 上是名字是空格的文件夾，"
            "Windows 上尾随空格被吃掉、等于直接装进当前目录），宿主扫技能哪个都不会去。\n"
            "  不想指定就别写这一格；要指定就写全，比如 --target ~/.claude/skills/intent-memory。",
            file=sys.stderr,
        )
        return 2

    target = Path(args.target).expanduser().resolve() if args.target else default_target()
    # `--target` 指到一个文件上（`…/skills/intent-memory/SKILL.md`，或者随手敲出的
    # `notes.txt`）时，`iterdir()` 会抛 NotADirectoryError，整条命令崩成 traceback。
    # 人给的是一个"位置"，得先把这个位置要的是目录说清楚；`--check` 也走这条。
    if target.exists() and not target.is_dir():
        print(f"--target 要的是一个技能目录，这是个文件：{target}", file=sys.stderr)
        print("  给一个目录（例如 ~/.claude/skills/intent-memory）；要装的东西不在这个位置上，就换一条路径。", file=sys.stderr)
        return 2
    created = not target.exists()
    changes = plan(target)
    drift = len(changes["add"]) + len(changes["update"]) + len(changes["remove"])
    stale = stale_copies(target)

    if args.check:
        report(changes, target, dry=True, stale=stale, remove_stale=False, created=created)
        return 1 if drift or stale else 0

    if not args.no_backup:
        archive = backup(target, target.name)
        if archive:
            print(f"data/ 已备份到 {archive}")
    code = install(target, changes, args.dry_run, args.force, stale=stale, remove_stale=args.remove_stale)
    if code == 0 and not args.dry_run:
        next_step()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
