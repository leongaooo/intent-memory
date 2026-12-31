"""崩溃留下的写锁会挡住之后每一次写入，这时要说清是哪把锁、谁占的、该不该删。

0.7.36 真跑出来的那句话是 `Data is locked; check the writer before removing a
stale lock`：不说锁文件在哪、谁占着、从什么时候开始。锁本身不会自动清是故意的，
于是人只有两条路可走——一直等下去，或者直接把锁删了、正好撞上另一个进程在写。
第一句英文是既有用例认的稳定标识，留在原处；要补的是它后面那几行。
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


class WriteLockWordingTest(unittest.TestCase):
    def store(self, temp: str) -> Path:
        root = Path(temp) / "store"
        (root / "data").mkdir(parents=True)
        return root

    def test_stale_lock_says_which_file_who_holds_and_next_step(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            lock = root / "data" / ".write.lock"
            lock.write_text(
                "pid=4242\ntime=2026-12-30T01:00:00+00:00\n", encoding="utf-8"
            )
            with self.assertRaises(ValueError) as caught:
                with intent.write_lock(root):
                    pass
            message = str(caught.exception)
            self.assertIn("锁文件 data/.write.lock", message)
            self.assertIn("pid=4242", message)
            self.assertIn("2026-12-30T01:00:00+00:00", message)
            self.assertIn("删掉这个锁文件", message)
            self.assertIn("不确定就先别删", message)

    def test_lock_without_writer_info_still_says_where(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            (root / "data" / ".write.lock").write_text("", encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                with intent.write_lock(root):
                    pass
            message = str(caught.exception)
            self.assertIn("锁文件 data/.write.lock", message)
            self.assertIn("里面没有写谁占着", message)
            self.assertIn("删掉这个锁文件", message)

    def test_lock_is_released_after_a_normal_write(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.store(temp)
            with intent.write_lock(root):
                pass
            self.assertFalse((root / "data" / ".write.lock").exists())
            with intent.write_lock(root):
                pass


class LockOwnerLivenessTest(unittest.TestCase):
    """锁上写着 pid，就把「这个 pid 还在不在」判出来。

    只写「如果那个 pid 已经不在了」等于把判断留给读的人：他不会去翻进程列表。
    判断只在 POSIX 上做（送信号 0，不真发信号）；Windows 与 pid<=0 一律不判。
    """

    def lock_with(self, pid: str, time: str = "2026-12-30T01:00:00+00:00") -> Path:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "store"
        (root / "data").mkdir(parents=True)
        (root / "data" / ".write.lock").write_text(
            f"pid={pid}\ntime={time}\n", encoding="utf-8"
        )
        return root

    def message_for(self, root: Path) -> str:
        with self.assertRaises(ValueError) as caught:
            with intent.write_lock(root):
                pass
        return str(caught.exception)

    @unittest.skipIf(os.name == "nt", "Windows 上不判进程存活")
    def test_pid_that_is_gone_is_named_as_stale(self) -> None:
        message = self.message_for(self.lock_with("999999"))
        self.assertIn("在本机已经没有了", message)
        self.assertIn("删掉这个锁文件再重试就行", message)

    @unittest.skipIf(os.name == "nt", "Windows 上不判进程存活")
    def test_pid_that_is_still_running_says_wait(self) -> None:
        message = self.message_for(self.lock_with(str(os.getpid())))
        self.assertIn("在本机还在跑", message)
        self.assertNotIn("在本机已经没有了", message)

    def test_non_positive_pids_are_never_probed(self) -> None:
        """pid 0 打的是整个进程组、-1 打的是所有进程，这种号码不许送信号。"""
        self.assertIsNone(intent.pid_is_running(0))
        self.assertIsNone(intent.pid_is_running(-1))

    def test_lock_without_pid_makes_no_liveness_claim(self) -> None:
        message = self.message_for(self.lock_with(""))
        self.assertNotIn("在本机已经没有了", message)
        self.assertNotIn("在本机还在跑", message)


if __name__ == "__main__":
    unittest.main()
