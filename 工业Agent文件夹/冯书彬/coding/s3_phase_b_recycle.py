"""S3 阶段 B · Windows 回收站发送器（唯一删除通道）。

安全口径：所有销毁动作必须经本模块 SHFileOperationW(FOF_ALLOWUNDO)，
即「送入回收站、可恢复」；禁止 rm / del / 直接永久删除。
小批量调用（每批 <= 10 个文件），逐批返回可核验结果。
"""

import ctypes
from ctypes import wintypes
from pathlib import Path


class _ShFileOpStructW(ctypes.Structure):
    """SHFILEOPSTRUCTW 的 ctypes 镜像；字段顺序与 Windows SDK 一致。"""

    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


class RecycleBinSender:
    """把指定文件送入 Windows 回收站，绝不永久删除。

    参数:
        max_batch: 单批上限（安全规范要求 <= 10）。
    返回:
        send(paths) -> dict，含每批 rc / aborted / 路径与逐文件存在性。
    """

    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400

    def __init__(self, max_batch=10):
        """初始化；max_batch 大于 10 时强制收敛到 10。"""
        self.max_batch = min(int(max_batch), 10)

    @staticmethod
    def _operation(paths):
        """执行一次 SHFileOperationW。

        参数:
            paths: 绝对路径列表（<= max_batch）。
        返回:
            (rc, aborted)；rc=0 且 aborted=False 表示成功。
        """
        op = _ShFileOpStructW()
        op.hwnd = None
        op.wFunc = RecycleBinSender.FO_DELETE
        # pFrom 必须是「双 NUL 结尾」的多重字符串；ctypes 会再补一个 NUL。
        op.pFrom = "\0".join(str(p) for p in paths) + "\0\0"
        op.pTo = None
        op.fFlags = (RecycleBinSender.FOF_SILENT |
                    RecycleBinSender.FOF_NOCONFIRMATION |
                    RecycleBinSender.FOF_ALLOWUNDO |
                    RecycleBinSender.FOF_NOERRORUI)
        op.fAnyOperationsAborted = False
        op.hNameMappings = None
        op.lpszProgressTitle = None
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return rc, bool(op.fAnyOperationsAborted)

    def verify(self, paths):
        """只读复核一组路径是否已从原位置消失。

        返回:
            [{"path": str, "exists": bool}, ...]
        """
        return [{"path": str(p), "exists": Path(p).exists()} for p in paths]

    def send(self, paths):
        """分小批把文件送入回收站；任一批失败即停止后续批次。

        参数:
            paths: 绝对路径列表；调用前须已确认全部为拟销毁目标。
        返回:
            {"batches": [...], "all_ok": bool, "pre_verify": [...],
             "post_verify": [...], "stopped_early": bool}
        """
        items = [Path(p) for p in paths]
        pre = self.verify(items)
        missing = [x["path"] for x in pre if not x["exists"]]
        batches = []
        stopped = False
        for start in range(0, len(items), self.max_batch):
            chunk = items[start:start + self.max_batch]
            rc, aborted = self._operation(chunk)
            batch = {
                "index": len(batches) + 1,
                "paths": [str(p) for p in chunk],
                "rc": rc,
                "aborted": aborted,
                "ok": rc == 0 and not aborted,
                "post_verify": self.verify(chunk),
            }
            batch["all_absent"] = all(not x["exists"]
                                      for x in batch["post_verify"])
            batches.append(batch)
            if not (batch["ok"] and batch["all_absent"]):
                stopped = True
                break
        return {
            "batches": batches,
            "all_ok": bool(batches) and not stopped and not missing
            and all(b["ok"] and b["all_absent"] for b in batches),
            "pre_verify": pre,
            "missing_before_send": missing,
            "post_verify": self.verify(items),
            "stopped_early": stopped,
        }


class RecycleProbe:
    """用一次性临时文件验证回收站机制可用（不触碰任何项目文件）。"""

    def __init__(self, sender=None):
        """参数: sender: RecycleBinSender 实例；缺省自动创建。"""
        self.sender = sender or RecycleBinSender()

    def run(self):
        """在系统临时目录创建探针 → 送回收站 → 复核。

        返回:
            {"probe_path": str, "rc_ok": bool, "absent": bool,
             "ok": bool}；探针内容为非敏感的纯文本标记。
        """
        import os
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="s3_recycle_probe_", suffix=".txt")
        os.write(fd, b"S3 phase B recycle-bin probe (no secret data)\n")
        os.close(fd)
        res = self.sender.send([tmp])
        b = res["batches"][0] if res["batches"] else {}
        return {
            "probe_path": tmp,
            "rc_ok": bool(b.get("ok")),
            "absent": not Path(tmp).exists(),
            "ok": bool(res["all_ok"]),
        }
