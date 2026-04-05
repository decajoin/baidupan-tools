#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
nnnbaidu — 类似 nnn 的终端文件浏览器，用于百度网盘上传 & 下载。

上传模式（默认）：浏览本地文件，选中后上传到百度网盘 Sharing 目录。
下载模式：浏览百度网盘 Sharing 目录，选中后下载到本地。

用法：
  nnnbaidu [目录]                         # 上传模式，浏览本地
  nnnbaidu --download                     # 下载模式，浏览网盘
  nnnbaidu --download --download-dir ~/out

上传模式快捷键：
  j/↓  k/↑        上下移动          h/←/BS  l/→/Enter  目录导航
  Space            选中/取消          a   全选/取消全选
  u                开始上传           r   设置远端子路径
  .  显示隐藏文件   /  搜索过滤        q/Esc 退出

下载模式快捷键：
  j/↓  k/↑        上下移动          h/←/BS  l/→/Enter  目录导航
  Space            选中/取消          a   全选/取消全选
  d                开始下载           p   设置下载路径
  R                刷新当前目录       /   搜索过滤
  .  显示隐藏文件   q/Esc 退出
"""
from __future__ import annotations

import argparse
import curses
import locale
import os
import sys
import time
import unicodedata
from typing import Any, Dict, List, Optional, Set

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

# ---------------------------------------------------------------------------
# Utilities（终端显示：东亚字符宽、截断、人类可读大小）
# ---------------------------------------------------------------------------

def display_width(s: str) -> int:
    """返回字符串在等宽终端中的显示宽度（全角计 2，其余计 1）。"""
    w = 0
    for ch in s:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            w += 2
        else:
            w += 1
    return w


def truncate_to_width(s: str, max_w: int) -> str:
    """按显示宽度截断，避免截在半角/全角边界上出错。"""
    w = 0
    for i, ch in enumerate(s):
        cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if w + cw > max_w:
            return s[:i]
        w += cw
    return s


def pad_to_width(s: str, target: int) -> str:
    """用空格右填充到目标显示宽度。"""
    diff = target - display_width(s)
    return s + " " * max(diff, 0)


def human_size(n: int) -> str:
    """将字节数格式化为简短可读字符串（B/K/M/G/T/P）。"""
    for u in ("B", "K", "M", "G", "T"):
        if abs(n) < 1024:
            return f"{n}{u}" if u == "B" else f"{n:.1f}{u}"
        n /= 1024  # type: ignore[assignment]
    return f"{n:.1f}P"


def safe_stat(path: str):
    """对路径做 stat（跟随符号链接）；失败返回 None。"""
    try:
        return os.stat(path, follow_symlinks=True)
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Data（列表中的一行：本地路径或网盘 path + 元数据）
# ---------------------------------------------------------------------------

class Entry:
    """TUI 列表项：名称、完整路径、是否目录、字节大小（文件）、网盘 fs_id（下载用）。"""

    __slots__ = ("name", "path", "is_dir", "size", "fs_id")

    def __init__(self, name: str, path: str, is_dir: bool, size: int, fs_id: int = 0):
        self.name = name
        self.path = path
        self.is_dir = is_dir
        self.size = size
        self.fs_id = fs_id


MODE_UPLOAD = "upload"
MODE_DOWNLOAD = "download"

# ---------------------------------------------------------------------------
# TUI（curses 主界面：扫描、绘制、按键、与上传/下载意图标志）
# ---------------------------------------------------------------------------

class NnnBaidu:
    """类 nnn 的双模式文件浏览器：上传模式浏览本地，下载模式浏览 Sharing 远端。"""

    HEADER_LINES = 1
    FOOTER_LINES = 2

    def __init__(
        self,
        stdscr: "curses.window",
        *,
        mode: str = MODE_UPLOAD,
        start_dir: str = ".",
        remote_sub: str = "",
        client: Any = None,
        remote_root: str = "",
        download_dir: str = "",
    ):
        """
        :param stdscr: curses 标准屏
        :param mode: MODE_UPLOAD 或 MODE_DOWNLOAD
        :param start_dir: 上传模式起始本地目录
        :param remote_sub: 上传到 Sharing 下的相对子路径
        :param client: 下载模式用的 SharingClient
        :param remote_root: 下载模式下列举的根路径（一般为 sharing_root()）
        :param download_dir: 下载落盘目录
        """
        self.scr = stdscr
        self.mode = mode
        self.entries: List[Entry] = []
        self.cursor = 0
        self.scroll = 0
        self.selected: Set[str] = set()
        self.show_hidden = False
        self.filter = ""
        self.msg = ""
        self.msg_ts = 0.0
        self.want_upload = False
        self.want_download = False
        self.want_quit = False

        # upload-mode fields
        self.remote_sub = remote_sub

        # download-mode fields
        self._client = client
        self._remote_root = remote_root
        self.download_dir = download_dir or os.getcwd()
        self._entry_cache: Dict[str, Entry] = {}

        if mode == MODE_DOWNLOAD:
            self.cwd = remote_root
        else:
            self.cwd = os.path.abspath(start_dir)

        self._init_colors()
        self._scan()

    # -- colours --

    def _init_colors(self):
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_GREEN, -1)
        curses.init_pair(3, curses.COLOR_BLACK, curses.COLOR_WHITE)
        curses.init_pair(4, curses.COLOR_YELLOW, -1)
        curses.init_pair(5, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(6, curses.COLOR_BLACK, curses.COLOR_GREEN)
        curses.init_pair(7, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(8, curses.COLOR_WHITE, curses.COLOR_MAGENTA)
        self.C_DIR = curses.color_pair(1) | curses.A_BOLD
        self.C_SEL = curses.color_pair(2) | curses.A_BOLD
        self.C_BAR = curses.color_pair(3)
        self.C_MSG = curses.color_pair(4) | curses.A_BOLD
        self.C_HDR = curses.color_pair(5) | curses.A_BOLD
        self.C_CUR_SEL = curses.color_pair(6) | curses.A_BOLD
        self.C_CUR_DIR = curses.color_pair(7) | curses.A_BOLD
        self.C_HDR_DL = curses.color_pair(8) | curses.A_BOLD

    # -- scanning --

    def _scan(self):
        if self.mode == MODE_DOWNLOAD:
            self._scan_remote()
        else:
            self._scan_local()

    def _scan_local(self):
        self.entries.clear()
        try:
            names = os.listdir(self.cwd)
        except PermissionError:
            self._flash("权限不足: " + self.cwd)
            return

        dirs: List[Entry] = []
        files: List[Entry] = []
        filt = self.filter.lower()
        for name in names:
            if not self.show_hidden and name.startswith("."):
                continue
            if filt and filt not in name.lower():
                continue
            full = os.path.join(self.cwd, name)
            st = safe_stat(full)
            is_dir = os.path.isdir(full)
            size = st.st_size if st and not is_dir else 0
            (dirs if is_dir else files).append(Entry(name, full, is_dir, size))

        dirs.sort(key=lambda e: e.name.lower())
        files.sort(key=lambda e: e.name.lower())
        self.entries = dirs + files
        self._clamp_cursor()

    def _scan_remote(self):
        self.entries.clear()
        self._flash("加载中…")
        self._draw()

        try:
            items = self._client.list_all(self.cwd)
        except Exception as exc:
            self._flash(f"加载失败: {exc}")
            return

        dirs: List[Entry] = []
        files: List[Entry] = []
        filt = self.filter.lower()

        for it in items:
            name = it.get("server_filename", "")
            path = it.get("path", "")
            is_dir = int(it.get("isdir", 0)) == 1
            size = int(it.get("size", 0)) if not is_dir else 0
            fs_id = int(it.get("fs_id", it.get("fsid", 0)))

            if not self.show_hidden and name.startswith("."):
                continue
            if filt and filt not in name.lower():
                continue

            e = Entry(name, path, is_dir, size, fs_id)
            self._entry_cache[path] = e
            (dirs if is_dir else files).append(e)

        dirs.sort(key=lambda e: e.name.lower())
        files.sort(key=lambda e: e.name.lower())
        self.entries = dirs + files
        self._clamp_cursor()

    def _clamp_cursor(self):
        if self.cursor >= len(self.entries):
            self.cursor = max(0, len(self.entries) - 1)
        self._fix_scroll()

    # -- scroll --

    def _page_h(self) -> int:
        h, _ = self.scr.getmaxyx()
        return max(1, h - self.HEADER_LINES - self.FOOTER_LINES)

    def _fix_scroll(self):
        ph = self._page_h()
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        elif self.cursor >= self.scroll + ph:
            self.scroll = self.cursor - ph + 1

    # -- messages --

    def _flash(self, msg: str):
        self.msg = msg
        self.msg_ts = time.time()

    # -- drawing --

    def _safe_addstr(self, y: int, x: int, text: str, attr: int = 0):
        h, w = self.scr.getmaxyx()
        if y < 0 or y >= h or x >= w:
            return
        try:
            self.scr.addnstr(y, x, text, max(w - x, 0), attr)
        except curses.error:
            pass

    def _draw(self):
        self.scr.erase()
        h, w = self.scr.getmaxyx()
        if h < 4 or w < 20:
            self._safe_addstr(0, 0, "终端太小")
            self.scr.refresh()
            return

        ph = self._page_h()
        is_dl = self.mode == MODE_DOWNLOAD

        # --- header ---
        tag = " [下载] " if is_dl else " [上传] "
        path_w = w - display_width(tag)
        path_s = self.cwd
        if display_width(path_s) > path_w:
            path_s = "…" + self.cwd[-(path_w - 2):]
        hdr = tag + path_s
        hdr_attr = self.C_HDR_DL if is_dl else self.C_HDR
        self._safe_addstr(0, 0, pad_to_width(hdr, w), hdr_attr)

        # --- file list ---
        if not self.entries:
            hint = "(空目录)" if not self.filter else "(无匹配)"
            self._safe_addstr(self.HEADER_LINES, 2, hint, curses.A_DIM)
        else:
            for vi in range(ph):
                idx = self.scroll + vi
                if idx >= len(self.entries):
                    break
                e = self.entries[idx]
                row = self.HEADER_LINES + vi
                is_cur = idx == self.cursor
                is_sel = e.path in self.selected

                mark = "*" if is_sel else " "
                suffix = "/" if e.is_dir else ""
                size_s = human_size(e.size) if not e.is_dir else ""

                size_col = 8
                prefix = f" {mark} "
                name_max = w - len(prefix) - size_col - 2
                name_disp = truncate_to_width(e.name + suffix, max(name_max, 4))
                name_disp = pad_to_width(name_disp, max(name_max, 4))
                size_disp = size_s.rjust(size_col)
                line = prefix + name_disp + " " + size_disp

                if is_cur and is_sel:
                    attr = self.C_CUR_SEL
                elif is_cur:
                    attr = self.C_CUR_DIR if e.is_dir else curses.A_REVERSE
                elif is_sel:
                    attr = self.C_SEL
                elif e.is_dir:
                    attr = self.C_DIR
                else:
                    attr = curses.A_NORMAL

                self._safe_addstr(row, 0, pad_to_width(line, w), attr)

        # --- status bar ---
        stat_y = h - 2
        n_sel = len(self.selected)

        if is_dl:
            dl_label = self.download_dir
            if n_sel:
                stat = f" 已选 {n_sel} 项 | 下载到: {dl_label}"
            else:
                stat = f" {len(self.entries)} 项 | 下载到: {dl_label}"
        else:
            remote_label = "Sharing/" + self.remote_sub if self.remote_sub else "Sharing/"
            if n_sel:
                stat = f" 已选 {n_sel} 项 | 远端: {remote_label}"
            else:
                stat = f" {len(self.entries)} 项 | 远端: {remote_label}"

        if self.filter:
            stat += f" | 过滤: {self.filter}"

        if self.msg and time.time() - self.msg_ts < 3:
            stat = " " + self.msg

        self._safe_addstr(stat_y, 0, pad_to_width(stat, w), self.C_BAR)

        # --- help bar ---
        help_y = h - 1
        if is_dl:
            help_t = " Space:选择  d:下载  p:下载路径  a:全选  R:刷新  /:搜索  q:退出"
        else:
            help_t = " Space:选择  u:上传  r:远端路径  a:全选  .:隐藏  /:搜索  q:退出"
        self._safe_addstr(help_y, 0, pad_to_width(help_t, w), curses.A_DIM)

        self.scr.refresh()

    # -- input helpers --

    def _read_line(self, prompt: str, default: str = "") -> Optional[str]:
        h, w = self.scr.getmaxyx()
        curses.curs_set(1)
        self.scr.timeout(-1)
        self._safe_addstr(h - 1, 0, pad_to_width(prompt, w), self.C_MSG)
        self.scr.refresh()

        buf = list(default)
        cx = len(prompt)

        def _redraw_buf():
            s = "".join(buf)
            self._safe_addstr(h - 1, cx, pad_to_width(s, w - cx), self.C_MSG)
            try:
                self.scr.move(h - 1, min(cx + display_width(s), w - 1))
            except curses.error:
                pass
            self.scr.refresh()

        _redraw_buf()

        while True:
            try:
                ch = self.scr.get_wch()
            except curses.error:
                continue
            if isinstance(ch, str):
                if ch in ("\n", "\r"):
                    break
                if ch == "\x1b":
                    curses.curs_set(0)
                    self.scr.timeout(120)
                    return None
                if ch in ("\x7f", "\b"):
                    if buf:
                        buf.pop()
                        _redraw_buf()
                    continue
                buf.append(ch)
                _redraw_buf()
            elif isinstance(ch, int):
                if ch in (curses.KEY_ENTER, 10, 13):
                    break
                if ch in (curses.KEY_BACKSPACE, 127, 8):
                    if buf:
                        buf.pop()
                        _redraw_buf()
                elif ch == 27:
                    curses.curs_set(0)
                    self.scr.timeout(120)
                    return None

        curses.curs_set(0)
        self.scr.timeout(120)
        return "".join(buf)

    def _confirm(self, prompt: str) -> bool:
        h, w = self.scr.getmaxyx()
        self._safe_addstr(h - 1, 0, pad_to_width(f" {prompt} [y/N] ", w), self.C_MSG)
        self.scr.refresh()
        self.scr.timeout(-1)
        try:
            ch = self.scr.getch()
            return ch in (ord("y"), ord("Y"))
        finally:
            self.scr.timeout(120)

    # -- navigation --

    def _enter_dir(self):
        if not self.entries:
            return
        e = self.entries[self.cursor]
        if e.is_dir:
            self.cwd = e.path
            self.cursor = 0
            self.scroll = 0
            self.filter = ""
            self._scan()

    def _go_up(self):
        if self.mode == MODE_DOWNLOAD:
            if self.cwd == self._remote_root:
                return
            parent = self.cwd.rsplit("/", 1)[0]
            if not parent:
                parent = "/"
            old = self.cwd.rsplit("/", 1)[-1]
            self.cwd = parent
            self.cursor = 0
            self.scroll = 0
            self.filter = ""
            self._scan()
            for i, e in enumerate(self.entries):
                if e.name == old:
                    self.cursor = i
                    self._fix_scroll()
                    break
        else:
            parent = os.path.dirname(self.cwd)
            if parent == self.cwd:
                return
            old = os.path.basename(self.cwd)
            self.cwd = parent
            self.cursor = 0
            self.scroll = 0
            self.filter = ""
            self._scan()
            for i, e in enumerate(self.entries):
                if e.name == old:
                    self.cursor = i
                    self._fix_scroll()
                    break

    # -- selection --

    def _toggle_sel(self):
        if not self.entries:
            return
        e = self.entries[self.cursor]
        if e.path in self.selected:
            self.selected.discard(e.path)
        else:
            self.selected.add(e.path)
        if self.cursor < len(self.entries) - 1:
            self.cursor += 1
            self._fix_scroll()

    def _toggle_all(self):
        paths = {e.path for e in self.entries}
        if paths.issubset(self.selected):
            self.selected -= paths
        else:
            self.selected |= paths

    # -- upload actions --

    def _count_local_files(self) -> int:
        n = 0
        for p in self.selected:
            if os.path.isfile(p):
                n += 1
            elif os.path.isdir(p):
                for _, _, fns in os.walk(p):
                    n += len(fns)
        return n

    def _total_local_size(self) -> int:
        total = 0
        for p in self.selected:
            if os.path.isfile(p):
                st = safe_stat(p)
                if st:
                    total += st.st_size
            elif os.path.isdir(p):
                for dp, _, fns in os.walk(p):
                    for fn in fns:
                        st = safe_stat(os.path.join(dp, fn))
                        if st:
                            total += st.st_size
        return total

    def _start_upload(self):
        if not self.selected:
            self._flash("未选择任何文件")
            return
        fc = self._count_local_files()
        if fc == 0:
            self._flash("所选项中没有文件")
            return
        ts = self._total_local_size()
        if self._confirm(f"上传 {len(self.selected)} 项 ({fc} 文件, {human_size(ts)}) ?"):
            self.want_upload = True

    def _set_remote(self):
        r = self._read_line("远端子路径 (Sharing/下): ", self.remote_sub)
        if r is not None:
            self.remote_sub = r.strip().strip("/")
            label = f"Sharing/{self.remote_sub}" if self.remote_sub else "Sharing/"
            self._flash(f"远端路径: {label}")

    # -- download actions --

    def _selected_remote_size(self) -> int:
        total = 0
        for p in self.selected:
            e = self._entry_cache.get(p)
            if e and not e.is_dir:
                total += e.size
        return total

    def _start_download(self):
        if not self.selected:
            self._flash("未选择任何文件")
            return
        n = len(self.selected)
        sz = self._selected_remote_size()
        hint = f"{human_size(sz)}+" if sz else ""
        label = f"下载 {n} 项"
        if hint:
            label += f" ({hint})"
        label += f" → {self.download_dir} ?"
        if self._confirm(label):
            self.want_download = True

    def _set_download_dir(self):
        r = self._read_line("下载到: ", self.download_dir)
        if r is not None:
            p = os.path.expanduser(r.strip())
            if p:
                self.download_dir = os.path.abspath(p)
                self._flash(f"下载路径: {self.download_dir}")

    # -- search --

    def _do_search(self):
        r = self._read_line("搜索: ", self.filter)
        if r is not None:
            self.filter = r
            self.cursor = 0
            self.scroll = 0
        self._scan()

    # -- main loop --

    def run(self):
        """阻塞式事件循环，直到用户退出或确认上传/下载（设置 want_* 标志）。"""
        curses.curs_set(0)
        self.scr.keypad(True)
        self.scr.timeout(120)

        while not self.want_quit and not self.want_upload and not self.want_download:
            self._draw()
            try:
                ch = self.scr.getch()
            except curses.error:
                continue
            if ch == -1:
                continue
            if ch == curses.KEY_RESIZE:
                self._fix_scroll()
                continue

            # --- movement (shared) ---
            if ch in (ord("j"), curses.KEY_DOWN):
                if self.entries and self.cursor < len(self.entries) - 1:
                    self.cursor += 1
                    self._fix_scroll()
            elif ch in (ord("k"), curses.KEY_UP):
                if self.entries and self.cursor > 0:
                    self.cursor -= 1
                    self._fix_scroll()
            elif ch in (ord("l"), curses.KEY_RIGHT, curses.KEY_ENTER, 10, 13):
                self._enter_dir()
            elif ch in (ord("h"), curses.KEY_LEFT, curses.KEY_BACKSPACE, 127, 8):
                self._go_up()
            elif ch in (ord("g"), curses.KEY_HOME):
                self.cursor = 0
                self._fix_scroll()
            elif ch in (ord("G"), curses.KEY_END):
                if self.entries:
                    self.cursor = len(self.entries) - 1
                    self._fix_scroll()
            elif ch == curses.KEY_PPAGE:
                self.cursor = max(0, self.cursor - self._page_h())
                self._fix_scroll()
            elif ch == curses.KEY_NPAGE:
                if self.entries:
                    self.cursor = min(len(self.entries) - 1, self.cursor + self._page_h())
                    self._fix_scroll()

            # --- selection (shared) ---
            elif ch == ord(" "):
                self._toggle_sel()
            elif ch == ord("a"):
                self._toggle_all()

            # --- mode-specific actions ---
            elif self.mode == MODE_UPLOAD and ch in (ord("u"), 21):
                self._start_upload()
            elif self.mode == MODE_UPLOAD and ch == ord("r"):
                self._set_remote()
            elif self.mode == MODE_DOWNLOAD and ch == ord("d"):
                self._start_download()
            elif self.mode == MODE_DOWNLOAD and ch == ord("p"):
                self._set_download_dir()
            elif self.mode == MODE_DOWNLOAD and ch == ord("R"):
                self._flash("刷新中…")
                self._scan()

            # --- shared actions ---
            elif ch == ord("."):
                self.show_hidden = not self.show_hidden
                self._scan()
            elif ch == ord("/"):
                self._do_search()

            # --- quit ---
            elif ch == 27:
                if self.filter:
                    self.filter = ""
                    self._scan()
                else:
                    self.want_quit = True
            elif ch == ord("q"):
                self.want_quit = True


# ---------------------------------------------------------------------------
# Upload execution
# ---------------------------------------------------------------------------

def _do_upload(selected: Set[str], remote_sub: str, upload_workers: int = 4) -> None:
    """将 TUI 中选中的本地路径展开为文件列表，按 Sharing 规则映射远端路径并上传。"""
    from baidu_sharing_lib import SharingClient, join_remote, norm_remote_path, sharing_root

    try:
        from tqdm import tqdm
    except ImportError:
        tqdm = None  # type: ignore[assignment]

    sr = sharing_root()
    pairs: list[tuple[str, str]] = []

    for path in sorted(selected):
        if os.path.isfile(path):
            base = os.path.basename(path)
            if remote_sub:
                rp = norm_remote_path(join_remote(sr, remote_sub, base))
            else:
                rp = norm_remote_path(join_remote(sr, base))
            pairs.append((path, rp))
        elif os.path.isdir(path):
            dir_name = os.path.basename(path.rstrip("/\\"))
            if remote_sub:
                base_remote = norm_remote_path(join_remote(sr, remote_sub, dir_name))
            else:
                base_remote = norm_remote_path(join_remote(sr, dir_name))
            for dp, _, fns in os.walk(path):
                rel = os.path.relpath(dp, path).replace("\\", "/")
                for fn in fns:
                    lp = os.path.join(dp, fn)
                    if rel == ".":
                        rp = join_remote(base_remote, fn)
                    else:
                        rp = join_remote(base_remote, rel, fn)
                    pairs.append((lp, norm_remote_path(rp)))

    if not pairs:
        print("无文件需要上传。")
        return

    print(f"\n{'='*60}")
    print(f"  Sharing 根: {sr}")
    if remote_sub:
        print(f"  子路径:     {remote_sub}")
    print(f"  文件总数:   {len(pairs)}")
    print(f"{'='*60}\n")

    for lp, rp in pairs[:15]:
        print(f"  {os.path.basename(lp)}  →  {rp}")
    if len(pairs) > 15:
        print(f"  … 另有 {len(pairs) - 15} 个文件")
    print()

    client = SharingClient(upload_workers=upload_workers)
    if tqdm is not None:
        it = tqdm(pairs, desc="上传文件", unit="个", total=len(pairs), dynamic_ncols=True)
        for lp, rp in it:
            it.set_postfix(file=os.path.basename(rp)[:28], refresh=False)
            client.upload_file(lp, rp, show_progress=True)
    else:
        for i, (lp, rp) in enumerate(pairs, 1):
            print(f"[{i}/{len(pairs)}] {rp}")
            client.upload_file(lp, rp, show_progress=False)

    print(f"\n上传完成！共 {len(pairs)} 个文件。\n")


# ---------------------------------------------------------------------------
# Download execution
# ---------------------------------------------------------------------------

def _do_download(
    selected: Set[str],
    entry_cache: Dict[str, Entry],
    download_dir: str,
    client: Any,
) -> None:
    """将选中项转为 (fs_id, 远端路径, 本地路径)，目录则 walk_remote_tree 后批量下载。"""
    from baidu_sharing_lib import norm_remote_path, join_remote

    try:
        from tqdm import tqdm
    except ImportError:
        tqdm = None  # type: ignore[assignment]

    # (fs_id, remote_path, local_path)
    triplets: list[tuple[int, str, str]] = []

    for rpath in sorted(selected):
        cached = entry_cache.get(rpath)
        is_dir = cached.is_dir if cached else False

        if is_dir:
            dir_name = rpath.rsplit("/", 1)[-1]
            remote_files = client.walk_remote_tree(rpath)
            for rf in remote_files:
                rf_path = norm_remote_path(rf.get("path", ""))
                rf_fsid = int(rf.get("fs_id", rf.get("fsid", 0)))
                rel = rf_path[len(rpath):].lstrip("/")
                local = os.path.join(download_dir, dir_name, rel.replace("/", os.sep))
                triplets.append((rf_fsid, rf_path, local))
        else:
            fs_id = cached.fs_id if cached else 0
            if fs_id == 0:
                fs_id = client.get_fs_id_for_remote_file(rpath)
            fname = rpath.rsplit("/", 1)[-1]
            local = os.path.join(download_dir, fname)
            triplets.append((fs_id, rpath, local))

    if not triplets:
        print("无文件需要下载。")
        return

    print(f"\n{'='*60}")
    print(f"  下载到:     {download_dir}")
    print(f"  文件总数:   {len(triplets)}")
    print(f"{'='*60}\n")

    for _, rp, lp in triplets[:15]:
        print(f"  {rp.rsplit('/', 1)[-1]}  →  {lp}")
    if len(triplets) > 15:
        print(f"  … 另有 {len(triplets) - 15} 个文件")
    print()

    os.makedirs(download_dir, exist_ok=True)

    if tqdm is not None:
        it = tqdm(triplets, desc="下载文件", unit="个", total=len(triplets), dynamic_ncols=True)
        for fs_id, rp, lp in it:
            it.set_postfix(file=rp.rsplit("/", 1)[-1][:28], refresh=False)
            client.download_to_path(fs_id, lp)
    else:
        for i, (fs_id, rp, lp) in enumerate(triplets, 1):
            print(f"[{i}/{len(triplets)}] {rp}")
            client.download_to_path(fs_id, lp)

    print(f"\n下载完成！共 {len(triplets)} 个文件。\n")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """解析 CLI，下载模式先建 SharingClient 再跑 curses；上传模式仅本地浏览后 _do_upload。"""
    locale.setlocale(locale.LC_ALL, "")

    ap = argparse.ArgumentParser(
        prog="nnnbaidu",
        description="nnnbaidu — 类 nnn 的百度网盘上传 & 下载工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("directory", nargs="?", default=".", help="起始浏览目录（上传模式，默认 .）")
    ap.add_argument("--remote-subpath", default="", help="预设远端子路径（上传模式）")
    ap.add_argument("--download", action="store_true", help="进入下载模式（浏览网盘文件）")
    ap.add_argument("--download-dir", default="", help="下载保存路径（下载模式，默认当前目录）")
    ap.add_argument("--workers", type=int, default=4,
                    help="分片并发上传线程数（默认 4，SVIP 可设 8~16）")
    args = ap.parse_args()

    if args.download:
        # --- download mode: need client before curses ---
        from baidu_sharing_lib import SharingClient, sharing_root

        client = SharingClient()
        remote_root = sharing_root()
        dl_dir = os.path.abspath(os.path.expanduser(args.download_dir)) if args.download_dir else os.getcwd()

        selected: Set[str] = set()
        entry_cache: Dict[str, Entry] = {}

        def _curses_dl(stdscr: "curses.window") -> bool:
            nonlocal selected, entry_cache, dl_dir
            app = NnnBaidu(
                stdscr,
                mode=MODE_DOWNLOAD,
                client=client,
                remote_root=remote_root,
                download_dir=dl_dir,
            )
            app.run()
            selected = app.selected
            entry_cache = app._entry_cache
            dl_dir = app.download_dir
            return app.want_download

        do_dl = curses.wrapper(_curses_dl)
        if do_dl and selected:
            _do_download(selected, entry_cache, dl_dir, client)
    else:
        # --- upload mode ---
        start = os.path.abspath(os.path.expanduser(args.directory))
        if not os.path.isdir(start):
            sys.exit(f"错误: 路径不存在或不是目录: {start}")

        selected_up: Set[str] = set()
        remote_sub = args.remote_subpath.strip().strip("/")

        def _curses_up(stdscr: "curses.window") -> bool:
            nonlocal selected_up, remote_sub
            app = NnnBaidu(stdscr, mode=MODE_UPLOAD, start_dir=start, remote_sub=remote_sub)
            app.run()
            selected_up = app.selected
            remote_sub = app.remote_sub
            return app.want_upload

        do_up = curses.wrapper(_curses_up)
        if do_up and selected_up:
            _do_upload(selected_up, remote_sub, upload_workers=args.workers)


if __name__ == "__main__":
    main()
