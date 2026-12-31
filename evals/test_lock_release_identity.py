"""写锁收尾只删自己那把：锁被外部删掉不算失败，被换成别人那把就不动。

0.7.37 收尾是裸 `lock.unlink()`。而 `locked_message` 教人的正是「删掉这个锁文件
再重试」——人按提示手动删、编辑器或清理工具顺手删、另一次运行把残留锁清掉，收尾
就会抛 FileNotFoundError。那时正文多半已经写进库了：命令报失败、库里其实写成了，
再跑一次就记两条；正文自己出错时，原错误也会被这句顶掉，真正的原因连影子都没有。
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "intent", Path(__file__).resolve().parents[1] / "scripts" / "intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


class LockReleaseIdentityTest(unittest.TestCase):
    def store(self, temp: str) -> Path:
        root = Path(temp) / "store"
        (root / "data").mkdir(parents=True)
        return root

    def lock(self, root: Path) -> Path:
        return root / "data" / ".write.lock"

    def test_finished_write_is_not_reported_as_failed_when_lock_disappears(self) -> None:
        """按提示手动删锁不该把一次已经写成的写入变成失败。"""
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            with intent.write_lock(root):
                (root / "data" / "state.json").write_text(
                    '{"revision": 5}', encoding="utf-8"
                )
                os.unlink(self.lock(root))  # 人按 locked_message 的建议手动删
            self.assertEqual(
                (root / "data" / "state.json").read_text(encoding="utf-8"),
                '{"revision": 5}',
            )

    def test_original_error_survives_a_vanished_lock(self) -> None:
        """正文自己出错时，人看到的必须是那个原因，不是找不到锁文件。"""
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            with self.assertRaises(ValueError) as caught:
                with intent.write_lock(root):
                    os.unlink(self.lock(root))
                    raise ValueError("这条事件缺 quote，补上再记")
            self.assertIn("缺 quote", str(caught.exception))

    def test_lock_replaced_by_another_writer_is_left_alone(self) -> None:
        """别人刚建的那把锁不能替人删掉——删了等于把互斥打开。"""
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            with intent.write_lock(root):
                lock = self.lock(root)
                os.unlink(lock)
                lock.write_text(
                    "pid=4242\ntime=2026-12-31T08:00:00+00:00\n", encoding="utf-8"
                )
            self.assertTrue(self.lock(root).exists())
            self.assertIn("pid=4242", self.lock(root).read_text(encoding="utf-8"))

    def test_normal_write_still_releases_the_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            with intent.write_lock(root):
                self.assertTrue(self.lock(root).exists())
            self.assertFalse(self.lock(root).exists())
            with intent.write_lock(root):
                pass

    def test_releasing_a_lock_that_is_already_gone_is_silent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            lock = self.store(temp) / "data" / ".write.lock"
            intent.release_lock(lock)  # 文件本来就不在

    def test_only_the_pid_written_inside_counts_as_ours(self) -> None:
        """认自己那把只看文件里的 pid：inode 在 Windows 上会被下一个文件捡走。"""
        with tempfile.TemporaryDirectory() as temp:
            lock = self.store(temp) / "data" / ".write.lock"
            lock.write_text(f"pid={os.getpid()}\ntime=x\n", encoding="utf-8")
            self.assertTrue(intent.lock_holds_pid(lock, os.getpid()))
            self.assertFalse(intent.lock_holds_pid(lock, os.getpid() + 1))


if __name__ == "__main__":
    unittest.main()
