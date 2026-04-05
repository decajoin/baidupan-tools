# -*- coding: utf-8 -*-
"""
将本地文件或目录上传到百度网盘应用目录下的 Sharing 中。

配置：在 scripts/baidu_config.py 中填写 ACCESS_TOKEN、PAN_APP_ROOT（若为空则仍可读对应环境变量）。

用法（目录）：
  python upload_to_sharing.py --local D:\\data\\project
  python upload_to_sharing.py --local D:\\data\\project --remote-subpath backup2026

用法（单文件）：
  python upload_to_sharing.py --local D:\\a.webp
  python upload_to_sharing.py --local D:\\a.webp --remote-subpath cards
  python upload_to_sharing.py --local D:\\a.webp --remote-path cards/重命名.webp

目录模式默认远端：Sharing/{本地文件夹名}/... ；--remote-subpath 时根为 Sharing/{remote-subpath}/...
单文件：默认 Sharing/{文件名}；--remote-subpath 为 Sharing/{子目录}/{本地文件名}；
      --remote-path 为 Sharing 下任意相对路径（含文件名），优先级最高。

上传时默认显示 tqdm 进度：外层「文件」数量，内层每个文件「分片」（约 4MB/片）；秒传时提示无需分片。
加 --no-progress 可关闭进度条。
"""
from __future__ import annotations

import argparse
import os
import sys

from tqdm import tqdm

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from baidu_sharing_lib import SharingClient, join_remote, norm_remote_path, sharing_root


def main() -> None:
    """根据本地是文件还是目录，构建 (本地路径, 远端路径) 列表并上传。"""
    p = argparse.ArgumentParser(description="本地上传至百度网盘 Sharing（支持文件或目录）")
    p.add_argument(
        "--local",
        required=True,
        help="本地文件或目录路径",
    )
    p.add_argument(
        "--remote-subpath",
        default="",
        help="Sharing 下的子目录（目录上传时为远端根；单文件时为父目录，见说明）",
    )
    p.add_argument(
        "--remote-path",
        default="",
        help="仅单文件：Sharing 下的相对路径，须含文件名，如 cards/out.webp",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印将要上传的路径，不调用接口",
    )
    p.add_argument(
        "--no-progress",
        action="store_true",
        help="关闭 tqdm 进度条（含分片进度与多文件总进度）",
    )
    p.add_argument(
        "--workers",
        type=int,
        default=4,
        help="分片并发上传线程数（默认 4，SVIP 可设更大值如 8~16）",
    )
    args = p.parse_args()

    local_root = os.path.abspath(os.path.expanduser(args.local))
    if not os.path.exists(local_root):
        raise SystemExit("本地路径不存在: %s" % local_root)

    # Sharing 在网盘上的根路径 + 待上传的本地/远端路径对
    sr = sharing_root()
    pairs = []

    # 单文件：--remote-path 优先，其次 --remote-subpath，否则 Sharing/文件名
    if os.path.isfile(local_root):
        if args.remote_path.strip() and args.remote_subpath.strip():
            raise SystemExit("单文件上传请勿同时使用 --remote-path 与 --remote-subpath")
        if args.remote_path.strip():
            rp = norm_remote_path(join_remote(sr, args.remote_path.strip().replace("\\", "/")))
        elif args.remote_subpath.strip():
            sub = args.remote_subpath.strip().replace("\\", "/")
            rp = norm_remote_path(
                join_remote(sr, sub, os.path.basename(local_root))
            )
        else:
            rp = norm_remote_path(join_remote(sr, os.path.basename(local_root)))
        pairs.append((local_root, rp))
    # 目录：远端根为 Sharing/[remote-subpath] 或 Sharing/[本地文件夹名]，再 walk 展开每个文件
    elif os.path.isdir(local_root):
        if args.remote_path.strip():
            raise SystemExit("--remote-path 仅用于上传单个文件")
        base_remote = sr
        if args.remote_subpath.strip():
            base_remote = join_remote(base_remote, args.remote_subpath.strip())
        else:
            base_remote = join_remote(base_remote, os.path.basename(local_root.rstrip("/\\")))
        base_remote = norm_remote_path(base_remote)
        for dirpath, _dirnames, filenames in os.walk(local_root):
            rel = os.path.relpath(dirpath, local_root)
            if rel == ".":
                rel_prefix = ""
            else:
                rel_prefix = rel.replace("\\", "/")
            for name in filenames:
                lp = os.path.join(dirpath, name)
                if rel_prefix:
                    rp = join_remote(base_remote, rel_prefix, name)
                else:
                    rp = join_remote(base_remote, name)
                pairs.append((lp, norm_remote_path(rp)))
    else:
        raise SystemExit("本地路径既不是文件也不是目录: %s" % local_root)

    print("Sharing 根: %s" % sr)
    if os.path.isdir(local_root):
        print("目标目录: %s" % base_remote)
    else:
        print("目标文件: %s" % pairs[0][1])
    print("共 %d 个文件" % len(pairs))

    # 仅打印映射，不调用 precreate / 分片上传
    if args.dry_run:
        for lp, rp in pairs[:50]:
            print("  %s -> %s" % (lp, rp))
        if len(pairs) > 50:
            print("  ... 另有 %d 个" % (len(pairs) - 50))
        return

    client = SharingClient(upload_workers=args.workers)
    show = not args.no_progress
    if show:
        file_iter = tqdm(
            pairs,
            desc="上传文件",
            unit="个",
            total=len(pairs),
            dynamic_ncols=True,
        )
    else:
        file_iter = pairs
    for i, (lp, rp) in enumerate(file_iter, 1):
        if not show:
            print("[%d/%d] %s" % (i, len(pairs), rp))
        elif hasattr(file_iter, "set_postfix"):
            file_iter.set_postfix(file=rp.rsplit("/", 1)[-1][:28], refresh=False)
        client.upload_file(lp, rp, show_progress=show)


if __name__ == "__main__":
    main()
