# -*- coding: utf-8 -*-
"""
从百度网盘 Sharing 下载：支持整目录递归或单个文件。

配置：在 scripts/baidu_config.py 中填写 ACCESS_TOKEN、PAN_APP_ROOT（若为空则仍可读对应环境变量）。

用法（目录，递归）：
  python download_from_sharing.py --local D:\\out
  python download_from_sharing.py --remote-subpath backup2026 --local D:\\out

用法（单文件）：
  python download_from_sharing.py --remote-file cards/HTML.webp --local D:\\out
    （--local 为已存在目录或以 \\ 结尾时，保存为 目录/原文件名）
  python download_from_sharing.py --remote-file cards/HTML.webp --local D:\\save\\a.webp
    （--local 为文件路径时，写入该路径）

--remote-file 与 --remote-subpath 请勿同时使用。
"""
from __future__ import annotations

import argparse
import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from baidu_sharing_lib import SharingClient, join_remote, norm_remote_path, sharing_root


def _local_is_directory(path: str) -> bool:
    """判断 --local 是否应视为「目录」：已存在目录，或路径以路径分隔符结尾。"""
    path = os.path.abspath(os.path.expanduser(path))
    if os.path.isdir(path):
        return True
    if path.endswith(os.sep) or path.endswith("/"):
        return True
    return False


def main() -> None:
    """解析参数，区分单文件与整目录递归下载，并调用 SharingClient。"""
    p = argparse.ArgumentParser(description="从百度网盘 Sharing 下载（支持目录或单文件）")
    p.add_argument(
        "--remote-subpath",
        default="",
        help="Sharing 下子目录，递归下载其下所有文件；默认空表示整个 Sharing 根",
    )
    p.add_argument(
        "--remote-file",
        default="",
        help="Sharing 下单个文件的相对路径（含文件名），如 cards/a.webp",
    )
    p.add_argument(
        "--local",
        required=True,
        help="本地保存目录，或单文件模式下的目标文件路径",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="只列出将下载的路径，不写入磁盘",
    )
    args = p.parse_args()

    if args.remote_file.strip() and args.remote_subpath.strip():
        raise SystemExit("请勿同时使用 --remote-file 与 --remote-subpath")

    # 远端 Sharing 根与 Open API 客户端（token、应用根从配置/环境变量读取）
    local_out = os.path.abspath(os.path.expanduser(args.local))
    sr = sharing_root()
    client = SharingClient()

    # 模式一：单文件 — 解析 fs_id 后下载到目录下的同名文件或 --local 指定的文件路径
    if args.remote_file.strip():
        rf = norm_remote_path(
            join_remote(sr, args.remote_file.strip().replace("\\", "/"))
        )
        fs_id = client.get_fs_id_for_remote_file(rf)
        if _local_is_directory(local_out):
            dest = os.path.join(local_out, os.path.basename(rf))
        else:
            dest = local_out
        print("远程文件: %s" % rf)
        print("本地目标: %s" % dest)
        if args.dry_run:
            print("完成（dry-run）。")
            return
        print("下载: %s" % rf)
        client.download_to_path(fs_id, dest)
        print("完成。")
        return

    # 模式二：目录（或 Sharing 根）— 递归列举所有文件并按相对路径落盘到 local_out
    if args.remote_subpath.strip():
        remote_root = norm_remote_path(join_remote(sr, args.remote_subpath.strip()))
    else:
        remote_root = norm_remote_path(sr)

    files = client.walk_remote_tree(remote_root)
    print("远程根: %s" % remote_root)
    print("共 %d 个文件" % len(files))

    # 将网盘 path 转为相对于 remote_root 的相对路径，再拼到本地 local_out
    prefix = remote_root.rstrip("/")
    for it in files:
        path = it.get("path")
        if not path:
            continue
        path = norm_remote_path(str(path))
        if prefix and path.startswith(prefix + "/"):
            rel = path[len(prefix) + 1 :]
        elif prefix and path == prefix:
            rel = os.path.basename(path)
        else:
            rel = path.lstrip("/")

        dest = os.path.join(local_out, rel.replace("/", os.sep))
        fs = it.get("fs_id", it.get("fsid"))
        if fs is None:
            print("跳过（无 fs_id）: %s" % path)
            continue

        if args.dry_run:
            print("  %s -> %s" % (path, dest))
            continue

        print("下载: %s" % path)
        client.download_to_path(int(fs), dest)

    if args.dry_run and not files:
        print("(无文件或远程目录为空，请检查路径与权限)")

    print("完成。")


if __name__ == "__main__":
    main()
