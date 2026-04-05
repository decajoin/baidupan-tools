# -*- coding: utf-8 -*-
"""
百度网盘脚本本地配置：请在此填写密钥与 token。

安全提示：勿将含真实值的本文件提交到公开仓库；若已泄露请尽快在开放平台重置密钥并重新授权。

优先级：本文件中的非空字符串优先；若某项为空或仅空白，再读取 oauth_login / baidu_sharing_lib
等模块中对应的环境变量（见各脚本说明）。
"""
from __future__ import annotations

# 开放平台「应用信息」中的 AppKey，对应环境变量 BAIDU_CLIENT_ID 或 BAIDU_APP_KEY
CLIENT_ID = ""
# 开放平台「应用信息」中的 SecretKey，对应 BAIDU_CLIENT_SECRET / BAIDU_SECRET_KEY
CLIENT_SECRET = ""

# 用户 OAuth 授权后得到的访问令牌；过期后用 REFRESH_TOKEN 通过 oauth_login.py refresh 刷新
ACCESS_TOKEN = ""
# 长期刷新令牌，用于换取新的 ACCESS_TOKEN；请保密
REFRESH_TOKEN = ""

# 网盘内该 Open 应用的数据根路径，须与控制台「申请接入的产品」一致，一般为 /apps/应用目录名
# 对应环境变量 BAIDU_PAN_APP_ROOT；Sharing 目录实际为 {PAN_APP_ROOT}/Sharing
PAN_APP_ROOT = "apps/应用目录名"

# 控制台或其它签名场景可能用到；本仓库 Sharing 上传/下载走 access_token，可不填
SIGN_KEY = ""
