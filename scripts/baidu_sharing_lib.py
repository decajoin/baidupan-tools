# -*- coding: utf-8 -*-
"""
百度网盘 Open API（本仓库 openapi_client）的 Sharing 目录上传/下载公共逻辑。

网盘端路径约定：{BAIDU_PAN_APP_ROOT}/Sharing/... ，其中 BAIDU_PAN_APP_ROOT 一般为
/apps/你的应用目录名 （与控制台应用一致）。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

# 保证可导入上级目录的 openapi_client
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    import baidu_config as _baidu_config  # type: ignore
except ImportError:
    _baidu_config = None  # type: ignore

import openapi_client
from openapi_client.api import fileinfo_api, fileupload_api, multimediafile_api

import urllib3
from tqdm import tqdm

# 默认分片大小（字节）；超大文件时 calc_block_size 会增大单片以满足片数上限
BLOCK_SIZE = 4 * 1024 * 1024
# 百度接口对单文件分片数量的上限；超过则需放大 BLOCK_SIZE
MAX_BLOCKS = 1024
# 网盘 REST 接口要求的 User-Agent
_PAN_UA = "pan.baidu.com"
# 空文件的 MD5，用于 block_list 占位
EMPTY_FILE_MD5 = hashlib.md5(b"").hexdigest()
# 分片上传失败时的重试次数与基础退避间隔（秒）
_UPLOAD_MAX_RETRIES = 3
_UPLOAD_RETRY_DELAY = 5


def calc_block_size(file_size: int) -> int:
    """根据文件大小计算分片尺寸，确保分片数 ≤ MAX_BLOCKS (1024)。"""
    if file_size <= 0:
        return BLOCK_SIZE
    n_blocks = (file_size + BLOCK_SIZE - 1) // BLOCK_SIZE
    if n_blocks <= MAX_BLOCKS:
        return BLOCK_SIZE
    bs = (file_size + MAX_BLOCKS - 1) // MAX_BLOCKS
    bs = ((bs + BLOCK_SIZE - 1) // BLOCK_SIZE) * BLOCK_SIZE
    return bs


def _check_errno(data: Any, ctx: str) -> Dict[str, Any]:
    """校验网盘 JSON 响应中的 errno，非 0 则抛 RuntimeError。"""
    if not isinstance(data, dict):
        raise RuntimeError("%s: 响应非 JSON 对象: %r" % (ctx, data))
    errno = data.get("errno")
    if errno is not None and int(errno) != 0:
        raise RuntimeError("%s: errno=%s %s" % (ctx, errno, data))
    return data


def _cfg_str(name: str) -> str:
    """读取 baidu_config 中的字符串项（非空），否则返回空字符串。"""
    if _baidu_config is not None:
        v = getattr(_baidu_config, name, None)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def load_access_token() -> str:
    """从配置或 BAIDU_ACCESS_TOKEN 环境变量加载 access_token；缺失则退出。"""
    t = _cfg_str("ACCESS_TOKEN") or os.environ.get("BAIDU_ACCESS_TOKEN", "").strip()
    if not t:
        raise SystemExit(
            "请在 scripts/baidu_config.py 中填写 ACCESS_TOKEN，或设置环境变量 BAIDU_ACCESS_TOKEN"
        )
    return t


def app_root() -> str:
    """网盘内 Open 应用根路径（如 /apps/应用名），规范化前导斜杠。"""
    r = _cfg_str("PAN_APP_ROOT") or os.environ.get("BAIDU_PAN_APP_ROOT", "").strip()
    r = r.rstrip("/")
    if not r:
        raise SystemExit(
            "请在 scripts/baidu_config.py 中填写 PAN_APP_ROOT（例如 /apps/你的应用名），"
            "或设置环境变量 BAIDU_PAN_APP_ROOT"
        )
    if not r.startswith("/"):
        r = "/" + r
    return r


def sharing_root() -> str:
    """应用根下用于本仓库脚本的共享目录：{app_root}/Sharing。"""
    return app_root() + "/Sharing"


def norm_remote_path(path: str) -> str:
    """统一为以 / 开头的网盘绝对路径。"""
    p = path.replace("\\", "/").strip()
    if not p.startswith("/"):
        p = "/" + p
    return p


def join_remote(*parts: str) -> str:
    """用 POSIX 风格拼接网盘路径片段，结果以 / 开头。"""
    base = ""
    for p in parts:
        p = p.replace("\\", "/").strip("/")
        if not p:
            continue
        base = base.rstrip("/") + "/" + p
    if not base.startswith("/"):
        base = "/" + base
    return base


def file_slice_md5s(local_path: str, block_size: int = BLOCK_SIZE) -> List[str]:
    """按分片读取本地文件，返回每片 MD5 十六进制串列表（空文件为单元素 EMPTY_FILE_MD5）。"""
    out: List[str] = []
    with open(local_path, "rb") as f:
        while True:
            chunk = f.read(block_size)
            if not chunk:
                break
            out.append(hashlib.md5(chunk).hexdigest())
    if not out:
        out.append(EMPTY_FILE_MD5)
    return out


class SharingClient:
    """封装 Sharing 目录下的上传（precreate + 分片 + create）、列举与下载（dlink）。"""

    def __init__(self, access_token: Optional[str] = None, upload_workers: int = 4):
        self.access_token = access_token or load_access_token()
        self._http = urllib3.PoolManager()
        self._mkdir_cache: set = set()
        self.upload_workers = max(1, upload_workers)

    def _api(self):
        """创建短时生命周期的 OpenAPI 客户端（with 上下文管理）。"""
        return openapi_client.ApiClient()

    def _xpan_make_dir(self, path: str, rtype: int = 1) -> Dict[str, Any]:
        """调用官方 file?method=make_dir 创建目录（precreate+create 的 isdir=1 常返回 errno=2）。"""
        qs = urlencode(
            {
                "method": "make_dir",
                "access_token": self.access_token,
                "openapi": "xpansdk",
            }
        )
        url = "https://pan.baidu.com/rest/2.0/xpan/file?" + qs
        body = urlencode({"path": path, "rtype": str(rtype)})
        r = self._http.request(
            "POST",
            url,
            body=body.encode("utf-8"),
            headers={
                "User-Agent": _PAN_UA,
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            },
        )
        txt = r.data.decode("utf-8", errors="replace")
        try:
            return json.loads(txt)
        except json.JSONDecodeError:
            raise RuntimeError(
                "make_dir 返回非 JSON (HTTP %s): %s" % (r.status, txt[:400])
            )

    def ensure_dir(self, remote_dir: str, rtype: int = 1) -> None:
        """在网盘上创建目录（已存在时忽略）。

        仅从 PAN_APP_ROOT 之下逐级创建；使用 make_dir 接口，而非 precreate(isdir=1)。
        """
        remote_dir = norm_remote_path(remote_dir)
        if remote_dir in self._mkdir_cache:
            return
        root = app_root().rstrip("/")
        if remote_dir == root:
            self._mkdir_cache.add(remote_dir)
            return
        if not remote_dir.startswith(root + "/"):
            raise RuntimeError(
                "目录路径必须在应用根目录之下: %s（根: %s）" % (remote_dir, root)
            )
        rel = remote_dir[len(root) + 1 :]
        parts = [p for p in rel.split("/") if p]
        cur = root
        for name in parts:
            cur = cur + "/" + name
            if cur in self._mkdir_cache:
                continue
            res = self._xpan_make_dir(cur, rtype=rtype)
            if not isinstance(res, dict):
                raise RuntimeError("make_dir %s: %r" % (cur, res))
            e = int(res.get("errno", 0))
            # 0 成功；-8 已存在；31061 文件已存在（部分接口）
            if e in (0, -8, 31061):
                self._mkdir_cache.add(cur)
                continue
            if e in (2, 31064):
                raise RuntimeError(
                    "make_dir %s 失败 errno=%s（请确认 PAN_APP_ROOT 与控制台"
                    "「申请接入的产品名称」对应路径完全一致，例如 /apps/该名称）: %s"
                    % (cur, e, res)
                )
            raise RuntimeError("make_dir %s: errno=%s %s" % (cur, e, res))
        self._mkdir_cache.add(remote_dir)

    def _upload_chunk(self, upload_api, seq: int, remote_path: str,
                      uploadid: str, chunk: bytes, filename: str) -> None:
        """上传单个分片，带自动重试。"""
        last_exc: Optional[Exception] = None
        for attempt in range(_UPLOAD_MAX_RETRIES):
            bio = io.BytesIO(chunk)
            bio.name = filename
            try:
                upload_api.pcssuperfile2(
                    self.access_token,
                    str(seq),
                    remote_path,
                    uploadid,
                    "tmpfile",
                    file=bio,
                )
                return
            except openapi_client.ApiException as e:
                last_exc = e
                if e.status in (500, 502, 503, 504) and attempt < _UPLOAD_MAX_RETRIES - 1:
                    wait = _UPLOAD_RETRY_DELAY * (attempt + 1)
                    tqdm.write(
                        "分片 %d 上传失败 (HTTP %s)，%ds 后重试 (%d/%d)…"
                        % (seq, e.status, wait, attempt + 2, _UPLOAD_MAX_RETRIES)
                    )
                    time.sleep(wait)
                    continue
                raise
            except (OSError, urllib3.exceptions.HTTPError) as e:
                last_exc = e
                if attempt < _UPLOAD_MAX_RETRIES - 1:
                    wait = _UPLOAD_RETRY_DELAY * (attempt + 1)
                    tqdm.write(
                        "分片 %d 网络错误，%ds 后重试 (%d/%d): %s"
                        % (seq, wait, attempt + 2, _UPLOAD_MAX_RETRIES, e)
                    )
                    time.sleep(wait)
                    continue
                raise
        raise last_exc  # type: ignore[misc]

    def _upload_parallel(self, upload_api, f, to_upload, blk,
                         remote_path, uploadid, fname, workers, pbar):
        """多线程并发上传分片，内存占用控制在 workers×2 个分片以内。"""
        with ThreadPoolExecutor(max_workers=workers) as pool:
            in_flight: Dict[Any, int] = {}  # future → chunk byte length

            for seq in to_upload:
                # 控制在途分片数，避免内存膨胀
                while len(in_flight) >= workers * 2:
                    done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                    for df in done:
                        df.result()
                        if pbar:
                            pbar.update(in_flight.pop(df))

                f.seek(seq * blk)
                chunk = f.read(blk)
                fut = pool.submit(
                    self._upload_chunk,
                    upload_api, seq, remote_path, uploadid, chunk, fname,
                )
                in_flight[fut] = len(chunk)

            for df in as_completed(in_flight):
                df.result()
                if pbar:
                    pbar.update(in_flight[df])

    def upload_file(
        self,
        local_path: str,
        remote_path: str,
        rtype: int = 3,
        show_progress: bool = True,
    ) -> None:
        """整文件上传：确保父目录、precreate、按需上传分片、create 落盘。"""
        remote_path = norm_remote_path(remote_path)
        parent = remote_path.rsplit("/", 1)[0]
        if parent:
            self.ensure_dir(parent, rtype=1)

        size = os.path.getsize(local_path)
        blk = calc_block_size(size)
        hashes = file_slice_md5s(local_path, blk)
        block_list = json.dumps(hashes, separators=(",", ":"))

        if blk != BLOCK_SIZE and show_progress:
            tqdm.write(
                "大文件自动调整分片: %dMB × %d 片"
                % (blk // (1024 * 1024), len(hashes))
            )

        with self._api() as client:
            upload = fileupload_api.FileuploadApi(client)
            pre = upload.xpanfileprecreate(
                self.access_token,
                remote_path,
                0,
                size,
                1,
                block_list,
                rtype=rtype,
            )
            pre = _check_errno(pre, "precreate %s" % remote_path)
            uploadid = pre.get("uploadid")
            if not uploadid:
                raise RuntimeError("precreate 未返回 uploadid: %s" % pre)

            rt = int(pre.get("return_type", 1))
            if rt == 2:
                need = set()
            else:
                raw = pre.get("block_list")
                if raw is None or len(raw) == 0:
                    need = set(range(len(hashes)))
                else:
                    need = set(int(x) for x in raw)

            to_upload = sorted(need)
            base_desc = os.path.basename(local_path) or remote_path.rsplit("/", 1)[-1] or "upload"
            if len(base_desc) > 36:
                base_desc = base_desc[:33] + "..."
            fname = os.path.basename(local_path) or "upload.bin"

            with open(local_path, "rb") as f:
                if not to_upload:
                    if show_progress:
                        tqdm.write("秒传（无需分片）: %s" % base_desc)
                else:
                    workers = min(self.upload_workers, len(to_upload))
                    upload_bytes = sum(
                        min(blk, size - seq * blk) for seq in to_upload
                    )
                    desc = "上传 %s" % base_desc
                    if workers > 1:
                        desc += " (%d线程)" % workers

                    pbar = (
                        tqdm(
                            total=upload_bytes,
                            unit="B",
                            unit_scale=True,
                            unit_divisor=1024,
                            desc=desc,
                            leave=False,
                        )
                        if show_progress
                        else None
                    )
                    try:
                        if workers > 1:
                            self._upload_parallel(
                                upload, f, to_upload, blk,
                                remote_path, uploadid, fname, workers, pbar,
                            )
                        else:
                            for seq in to_upload:
                                f.seek(seq * blk)
                                chunk = f.read(blk)
                                self._upload_chunk(
                                    upload, seq, remote_path, uploadid, chunk, fname,
                                )
                                if pbar:
                                    pbar.update(len(chunk))
                    finally:
                        if pbar:
                            pbar.close()

            cr = upload.xpanfilecreate(
                self.access_token,
                remote_path,
                0,
                size,
                uploadid,
                block_list,
                rtype=rtype,
            )
            _check_errno(cr, "create %s" % remote_path)

    def list_page(
        self,
        remote_dir: str,
        start: int = 0,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """列出网盘单层目录的一页条目（非递归）。"""
        remote_dir = norm_remote_path(remote_dir)
        with self._api() as client:
            info = fileinfo_api.FileinfoApi(client)
            data = info.xpanfilelist(
                self.access_token,
                dir=remote_dir,
                folder="0",
                start=str(start),
                limit=limit,
                order="name",
                desc=0,
                web="1",
                showempty=1,
            )
        data = _check_errno(data, "list %s" % remote_dir)
        items = data.get("list") or []
        if not isinstance(items, list):
            items = []
        for it in items:
            if "fs_id" not in it and "fsid" in it:
                it["fs_id"] = it["fsid"]
        return items

    def list_all(self, remote_dir: str) -> List[Dict[str, Any]]:
        """非递归列出单层目录。"""
        out: List[Dict[str, Any]] = []
        start = 0
        limit = 1000
        while True:
            page = self.list_page(remote_dir, start=start, limit=limit)
            if not page:
                break
            out.extend(page)
            if len(page) < limit:
                break
            start += len(page)
        return out

    def walk_remote_tree(self, remote_dir: str) -> List[Dict[str, Any]]:
        """递归列出 remote_dir 下所有文件（含子目录中的文件）。"""
        remote_dir = norm_remote_path(remote_dir)
        stack = [remote_dir]
        files: List[Dict[str, Any]] = []
        while stack:
            d = stack.pop()
            for it in self.list_all(d):
                path = it.get("path")
                if not path:
                    path = join_remote(d, it.get("server_filename", ""))
                path = norm_remote_path(str(path))
                isdir = int(it.get("isdir", 0))
                if isdir == 1:
                    stack.append(path)
                else:
                    it = dict(it)
                    it["path"] = path
                    files.append(it)
        return files

    def _nfc(self, s: str) -> str:
        """Unicode 正规化为 NFC，便于与网盘返回的文件名比较。"""
        return unicodedata.normalize("NFC", s)

    def _fs_from_list_item(
        self,
        it: Dict[str, Any],
        parent: str,
        target_path_nfc: str,
        target_name_nfc: str,
    ) -> Optional[int]:
        """若列表项与目标文件匹配则返回 fs_id；目录或名称不匹配返回 None。"""
        if int(it.get("isdir", 0)) == 1:
            return None
        p = it.get("path")
        if not p:
            p = join_remote(parent, it.get("server_filename", ""))
        p = norm_remote_path(str(p))
        sn = it.get("server_filename") or ""
        if self._nfc(p) == target_path_nfc:
            pass
        elif self._nfc(sn) != target_name_nfc:
            return None
        fs = it.get("fs_id", it.get("fsid"))
        return int(fs) if fs is not None else None

    def get_fs_id_for_remote_file(self, remote_file_path: str) -> int:
        """根据网盘绝对路径解析普通文件的 fs_id（用于单文件下载）。"""
        remote_file_path = norm_remote_path(remote_file_path)
        if remote_file_path.endswith("/"):
            raise RuntimeError("远程路径应为文件而非目录: %s" % remote_file_path)
        parent, name = remote_file_path.rsplit("/", 1)
        if not name:
            raise RuntimeError("无效远程文件路径: %s" % remote_file_path)
        parent = parent if parent else "/"
        target_path_nfc = self._nfc(remote_file_path)
        target_name_nfc = self._nfc(name)

        items = self.list_all(parent)
        for it in items:
            fs = self._fs_from_list_item(it, parent, target_path_nfc, target_name_nfc)
            if fs is not None:
                return fs

        with self._api() as client:
            info = fileinfo_api.FileinfoApi(client)
            try:
                sr = info.xpanfilesearch(
                    self.access_token,
                    name,
                    dir=parent,
                    recursion="0",
                    web="1",
                    num="100",
                    page="1",
                )
            except openapi_client.ApiException:
                sr = None
            if isinstance(sr, dict) and int(sr.get("errno", -1)) == 0:
                for it in sr.get("list") or []:
                    if not isinstance(it, dict):
                        continue
                    fs = self._fs_from_list_item(
                        it, parent, target_path_nfc, target_name_nfc
                    )
                    if fs is not None:
                        return fs

        lines = []
        for it in items:
            if int(it.get("isdir", 0)) == 1:
                lines.append("[目录] %s" % (it.get("server_filename") or "?"))
            else:
                lines.append(it.get("server_filename") or "?")
        hint = "\n  ".join(lines[:50]) if lines else "(目录为空或无权列出)"
        if len(lines) > 50:
            hint += "\n  ..."
        raise RuntimeError(
            "远程文件不存在或无权访问: %s\n"
            "请核对 --remote-file 是否与网盘上的文件名完全一致（含中文、后缀）。\n"
            "目录 %s 下列出的名称：\n  %s"
            % (remote_file_path, parent, hint)
        )

    def get_dlink(self, fs_id: int) -> str:
        """通过 multimedia file metas 获取带下载链路的 dlink（需再拼 access_token）。"""
        fsids = json.dumps([fs_id], separators=(",", ":"))
        with self._api() as client:
            mm = multimediafile_api.MultimediafileApi(client)
            meta = mm.xpanmultimediafilemetas(
                self.access_token,
                fsids,
                dlink="1",
            )
        meta = _check_errno(meta, "filemetas")
        lst = meta.get("list")
        if not lst:
            raise RuntimeError("filemetas 无 list: %s" % meta)
        item = lst[0]
        link = item.get("dlink")
        if not link:
            raise RuntimeError("无 dlink: %s" % item)
        return str(link)

    def download_to_path(self, fs_id: int, local_path: str) -> None:
        """根据 fs_id 拉取文件内容并写入 local_path（自动创建父目录）。"""
        link = self.get_dlink(fs_id)
        sep = "&" if "?" in link else "?"
        url = link + sep + urlencode({"access_token": self.access_token})
        os.makedirs(os.path.dirname(os.path.abspath(local_path)) or ".", exist_ok=True)
        r = self._http.request(
            "GET",
            url,
            headers={"User-Agent": "pan.baidu.com"},
            preload_content=True,
        )
        if r.status != 200:
            raise RuntimeError("下载失败 HTTP %s: %s" % (r.status, local_path))
        with open(local_path, "wb") as f:
            f.write(r.data)
