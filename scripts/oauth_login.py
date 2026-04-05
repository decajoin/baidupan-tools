# -*- coding: utf-8 -*-
"""
用应用的 AppKey / SecretKey 换取用户授权后的 access_token（OAuth2）。

说明：
  - AppKey、SecretKey 只是「应用身份」，不能代替用户登录网盘。
  - 必须由百度账号在网页上点「授权」后，才能拿到 access_token 与 refresh_token。
  - SignKey 多用于控制台或其它签名接口；本仓库调网盘 Open API 主要使用 access_token，
    一般不需要 SignKey。

凭证来源（优先 scripts/baidu_config.py 中的 CLIENT_ID / CLIENT_SECRET；为空时再用环境变量）：
  BAIDU_CLIENT_ID / BAIDU_APP_KEY、BAIDU_CLIENT_SECRET / BAIDU_SECRET_KEY

用法：
  python scripts\\oauth_login.py              # 设备码授权（推荐本机/服务器）
  python scripts\\oauth_login.py refresh      # 用已有 refresh_token 换新 access_token

拿到 token 后请写入 baidu_config.py 的 ACCESS_TOKEN / REFRESH_TOKEN。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse

import urllib3

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
try:
    import baidu_config as _baidu_config  # type: ignore
except ImportError:
    _baidu_config = None  # type: ignore

_DEVICE_SCOPE = "basic,netdisk"
_UA = "pan.baidu.com"
_DEVICE_CODE_URL = (
    "https://openapi.baidu.com/oauth/2.0/device/code"
    "?response_type=device_code&openapi=xpansdk"
)
_TOKEN_URL = "https://openapi.baidu.com/oauth/2.0/token"


def _cfg_str(name: str) -> str:
    """从 baidu_config 读取非空字符串配置项；模块缺失或变量为空时返回空字符串。"""
    if _baidu_config is not None:
        v = getattr(_baidu_config, name, None)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _load_creds():
    """加载 OAuth 客户端 ID/Secret（配置文件优先，否则环境变量）。"""
    cid = _cfg_str("CLIENT_ID") or os.environ.get("BAIDU_CLIENT_ID", "").strip()
    cid = cid or os.environ.get("BAIDU_APP_KEY", "").strip()
    sec = _cfg_str("CLIENT_SECRET") or os.environ.get("BAIDU_CLIENT_SECRET", "").strip()
    sec = sec or os.environ.get("BAIDU_SECRET_KEY", "").strip()
    if not cid or not sec:
        sys.exit(
            "请在 scripts/baidu_config.py 中填写 CLIENT_ID（AppKey）与 CLIENT_SECRET（SecretKey），"
            "或设置环境变量 BAIDU_CLIENT_ID / BAIDU_CLIENT_SECRET。"
        )
    return cid, sec


def _http_json(http: urllib3.PoolManager, method: str, url: str) -> dict:
    """发起 HTTP 请求并将响应体解析为 JSON；非 JSON 时退出进程。"""
    r = http.request(
        method,
        url,
        headers={"User-Agent": _UA},
        preload_content=True,
    )
    raw = r.data.decode("utf-8", errors="replace")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        sys.exit("接口返回非 JSON（HTTP %s）: %s" % (r.status, raw[:500]))
    return data


def cmd_device() -> None:
    """设备码流程：用户浏览器授权后轮询 token 端点直至拿到 access_token / refresh_token。"""
    client_id, client_secret = _load_creds()
    http = urllib3.PoolManager()
    q = urllib.parse.urlencode(
        {"client_id": client_id, "scope": _DEVICE_SCOPE},
        safe=",",
    )
    url = _DEVICE_CODE_URL + "&" + q
    d = _http_json(http, "GET", url)
    if d.get("error"):
        sys.exit("获取 device_code 失败: %s" % d)

    device_code = d.get("device_code")
    if not device_code:
        sys.exit("响应缺少 device_code: %s" % d)

    print("请在浏览器中打开下面地址，登录百度账号并同意授权：")
    print(d.get("verification_url", ""))
    print("\n如提示输入用户码，请输入：", d.get("user_code", ""))
    if d.get("qrcode_url"):
        print("\n或扫码：", d["qrcode_url"])
    print("\n完成授权后回到此窗口等待…\n")

    interval = int(d.get("interval") or 5)
    expires = int(d.get("expires_in") or 300)
    deadline = time.time() + expires - 5

    while time.time() < deadline:
        time.sleep(interval)
        q2 = urllib.parse.urlencode(
            {
                "grant_type": "device_token",
                "code": device_code,
                "client_id": client_id,
                "client_secret": client_secret,
            }
        )
        turl = _TOKEN_URL + "?" + q2 + "&openapi=xpansdk"
        td = _http_json(http, "GET", turl)
        err = td.get("error")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        if err:
            sys.exit("换取 token 失败: %s" % td)
        if td.get("access_token"):
            _print_tokens(td)
            return

    sys.exit("等待超时，请重新运行本脚本再次授权。")


def cmd_refresh() -> None:
    """使用配置文件或环境中的 refresh_token 换取新的 access_token（及可能的新 refresh_token）。"""
    client_id, client_secret = _load_creds()
    rt = _cfg_str("REFRESH_TOKEN") or os.environ.get("BAIDU_REFRESH_TOKEN", "").strip()
    if not rt:
        sys.exit(
            "请在 scripts/baidu_config.py 中填写 REFRESH_TOKEN，或设置环境变量 BAIDU_REFRESH_TOKEN。"
        )
    http = urllib3.PoolManager()
    q = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": rt,
            "client_id": client_id,
            "client_secret": client_secret,
        }
    )
    url = _TOKEN_URL + "?" + q + "&openapi=xpansdk"
    td = _http_json(http, "GET", url)
    if td.get("error"):
        sys.exit("刷新失败: %s" % td)
    if not td.get("access_token"):
        sys.exit("响应异常: %s" % td)
    _print_tokens(td)


def _print_tokens(td: dict) -> None:
    """将 token 响应字段格式化打印，便于用户粘贴回 baidu_config.py。"""
    print("—" * 50)
    print("access_token（写入 scripts/baidu_config.py 的 ACCESS_TOKEN）：")
    print(td.get("access_token", ""))
    print("\nrefresh_token（请保密保存，写入 baidu_config.py 的 REFRESH_TOKEN 供 refresh 子命令使用）：")
    print(td.get("refresh_token", ""))
    print("\nexpires_in（秒）:", td.get("expires_in"))
    print("—" * 50)
    print("\n请将上面 access_token / refresh_token 粘贴到 scripts/baidu_config.py 中对应变量。")


def main() -> None:
    """入口：默认 device 授权，可选 refresh 子命令。"""
    p = argparse.ArgumentParser(description="百度网盘 Open API：获取 / 刷新 access_token")
    p.add_argument(
        "command",
        nargs="?",
        default="device",
        choices=("device", "refresh"),
        help="device=设备码授权；refresh=用 refresh_token 刷新",
    )
    args = p.parse_args()
    if args.command == "device":
        cmd_device()
    else:
        cmd_refresh()


if __name__ == "__main__":
    main()
