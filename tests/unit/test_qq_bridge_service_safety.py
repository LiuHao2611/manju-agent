# -*- coding: utf-8 -*-
"""QQ 机器人服务控制的安全回归测试（prove-it 防再犯）。

背景：3949742250 因「频繁重登」被风控，3858741376 被永久封。
两次事故同一根因：服务控制层在 powershell 超时时 `taskkill /T` 杀整棵进程树，
连带杀掉已登录的 QQ/NapCat 会话；watchdog 异常时还自动 stop_all+start_all 强杀重登。

2026-10-27 修复：
  - server/routers.py `_run_ps1` 超时只杀包装进程，绝不杀树；
  - start_all.ps1 重定向 bridge 子进程 stdout，避免 wrapper 卡满 180s 超时；
  - watchdog.ps1 改为只检测+告警，绝不自动 stop_all+start_all。

这两个测试锁定「超时不再误杀 QQ 进程树」「watchdog 异常不再自动重启」，
故意用旧逻辑会失败、新逻辑必须通过——没有报过错的检查等于没加。
"""
import os
import sys
import time
import shutil
import subprocess
import tempfile
import unittest


def _pid_alive(pid):
    if not pid or pid <= 0:
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
            capture_output=True, text=True, timeout=5,
        )
        return str(pid) in out.stdout
    except Exception:
        return False


class TestRunPs1TimeoutNoTreeKill(unittest.TestCase):
    """复现封号根因：超时杀树会误杀已登录的 QQ 会话。"""

    def test_timeout_kills_only_wrapper_not_survivor(self):
        # 2026-11-30：routers.py 早已按域拆成 routers_core/_qq/_t2i/... ，
        # `_run_ps1` 现在住在 routers_qq。旧 import 路径 `from routers import _run_ps1`
        # 会 ImportError → 这条「别再杀 QQ 进程树」的守门常年失效（等于没加）。
        from routers_qq import _run_ps1  # 真实实现，非 mock

        with tempfile.TemporaryDirectory() as d:
            survivor = os.path.join(d, "survivor.py")
            with open(survivor, "w", encoding="utf-8") as f:
                f.write("import time\nwhile True:\n    time.sleep(1)\n")  # 模拟常驻的已登录 QQ
            pidfile = os.path.join(d, "pid.txt")
            wrapper = os.path.join(d, "wrapper.ps1")
            # wrapper 启动一个分离子进程（即已登录 QQ），然后自己卡住超过 timeout
            ps = (
                "$p = Start-Process -FilePath '%s' -ArgumentList '%s' -PassThru -WindowStyle Hidden\n"
                "Set-Content -Path '%s' -Value $p.Id\n"
                "Start-Sleep -Seconds 30\n"
            ) % (sys.executable, survivor, pidfile)
            with open(wrapper, "w", encoding="utf-8") as f:
                f.write(ps)

            # timeout 从 3s 提到 8s：powershell 冷启动 + Start-Process 拉起 survivor
            # 在繁忙机器上可能超过 3s，太短会让「wrapper 还没生出子进程就被杀」，
            # 测不到真正要测的东西（超时后不许杀整棵树）。
            rc, out = _run_ps1(wrapper, d, timeout=8)
            self.assertEqual(rc, -1, "应超时返回 -1；实际 out=%r" % out)

            # 2026-11-30：机器繁忙时 powershell.exe 启动可能超过 3s，wrapper 还没写出
            # pid 文件就被杀了 → 下面 open() 直接 FileNotFoundError，全量跑偶发变红。
            # 这里改成「等 pid 文件最多 10s」，且等不到就 skip（说明 survivor 压根没起来，
            # 本次没测到东西），绝不把「没测到」伪装成「通过」。
            deadline = time.time() + 10
            while not os.path.isfile(pidfile) and time.time() < deadline:
                time.sleep(0.2)
            if not os.path.isfile(pidfile):
                self.skipTest("powershell 启动过慢，survivor 未拉起（本次未测到，非通过）")
            with open(pidfile, "r", encoding="utf-8") as f:
                spid = int(f.read().strip())

            # 关键断言：模拟 QQ 的 survivor 在超时后必须仍然存活
            self.assertTrue(
                _pid_alive(spid),
                "超时后存活的 survivor（即已登录 QQ）被误杀——这正是封号根因，不能回归！",
            )
            try:
                subprocess.run(["taskkill", "/PID", str(spid), "/F"],
                               capture_output=True, timeout=5)
            except Exception:
                pass


class TestWatchdogNoAutoRestart(unittest.TestCase):
    """watchdog 检测到异常时只能告警，绝不能自动 stop_all+start_all 强杀重登。"""

    def test_unhealthy_watchdog_only_alerts(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        src = os.path.join(repo_root, "qq_bridge", "watchdog.ps1")
        if not os.path.isfile(src):
            self.skipTest("watchdog.ps1 不存在：%s" % src)

        with tempfile.TemporaryDirectory() as d:
            # 复制到临时目录，使其读取我们伪造的 logs（不碰真实日志）
            dst = os.path.join(d, "watchdog.ps1")
            shutil.copy(src, dst)
            logs = os.path.join(d, "logs")
            os.makedirs(logs, exist_ok=True)

            # 伪造「卡死」：最近 2 分钟内 >=8 条 NTEvent Timeout 错误
            stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            with open(os.path.join(logs, "bot.err"), "w", encoding="utf-8") as f:
                for _ in range(10):
                    f.write("%s [error] ActionFailed NTEvent Timeout xxx\n" % stamp)

            # 冷却时间戳设为 1 小时前，确保通过冷却直接进入恢复分支
            old = int((time.time() - 3600) * 1e7 + 116444736000000000)  # FILETIME
            with open(os.path.join(logs, ".napcat_last_reboot"), "w", encoding="ascii") as f:
                f.write(str(old))

            subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", dst],
                capture_output=True, text=True, timeout=60,
            )

            wd = os.path.join(logs, "watchdog.log")
            self.assertTrue(os.path.isfile(wd), "watchdog 未写出日志")
            # PowerShell Add-Content 默认按系统 ANSI 编码（中文 Windows=GBK）写日志，
            # 直接按 utf-8 读会出现乱码导致断言失败。改为对原始字节匹配，
            # 同时覆盖 utf-8 与 gbk 两种编码，彻底规避编码歧义。
            raw = open(wd, "rb").read()

            def _has(token):
                return token.encode("utf-8") in raw or token.encode("gbk") in raw

            self.assertTrue(
                _has("仅告警"),
                "watchdog 异常时应只告警不重启；日志未出现「仅告警」",
            )
            self.assertTrue(
                _has("未执行任何停止"),
                "watchdog 日志缺少「未执行任何停止/启动操作」——无法证明未自动重启",
            )
            # 负断言：绝不能真正调用 stop_all / start_all（封号根因）
            self.assertFalse(
                _has("已执行 stop_all") or _has("已执行 start_all"),
                "watchdog 仍执行了 stop_all/start_all——封号根因回归！",
            )


if __name__ == "__main__":
    unittest.main()
