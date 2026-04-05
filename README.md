# baidupan-tools

基于[百度网盘开放平台](https://pan.baidu.com/union) Open API 的 Python 工具：在网盘应用目录下的 **`Sharing`** 中上传、下载文件，并提供终端 TUI（交互方式类似 [nnn](https://github.com/jarun/nnn)）。

**路径约定：** 所有脚本操作的网盘根为 **`{PAN_APP_ROOT}/Sharing/...`**。`PAN_APP_ROOT` 必须与控制台「申请接入的产品」一致，一般为 **`/apps/你的产品目录名`**。

---

## 目录

- [功能](#功能)
- [环境要求](#环境要求)
- [安装](#安装)
- [配置与登录](#配置与登录)
- [使用说明](#使用说明)
- [仓库结构](#仓库结构)
- [更多文档与安全](#更多文档与安全)

---

## 功能

- **OAuth 设备码**：获取、刷新 `access_token` / `refresh_token`
- **命令行上传**：单文件或整目录 → `Sharing`
- **命令行下载**：按子目录递归下载，或下载单个网盘文件
- **TUI（`nnnbaidu`）**：键盘浏览本地或网盘，多选后上传或下载
- **`demo/`**：基于官方生成 SDK 的示例脚本

---

## 环境要求

- Python **3.10+**
- 已在百度开放平台创建应用并开通网盘相关能力

---

## 安装

```bash
git clone <你的仓库地址> baidupan-tools
cd baidupan-tools
pip install -r requirements.txt
```

依赖：`urllib3`、`python-dateutil`、`tqdm`。

---

## 配置与登录

### 1. 本地配置文件

```bash
cp scripts/baidu_config.example.py scripts/baidu_config.py
```

在 `scripts/baidu_config.py` 中至少填写：

| 变量 | 含义 |
|------|------|
| `CLIENT_ID` / `CLIENT_SECRET` | 控制台 AppKey / SecretKey |
| `ACCESS_TOKEN` | 用户授权后的访问令牌（见下节） |
| `PAN_APP_ROOT` | 应用根路径，例如 `/apps/你的产品名` |

`scripts/baidu_config.py` 已列入 `.gitignore`，**勿将含真实密钥的版本提交到公开仓库**。若某项在文件中留空，会尝试读取同名环境变量（如 `BAIDU_ACCESS_TOKEN`、`BAIDU_PAN_APP_ROOT`）；完整列表见 [scripts/README.md](scripts/README.md)。

### 2. 获取与刷新 Token

首次授权（浏览器完成设备码流程后，把终端里的 token 写入配置或环境变量）：

```bash
python scripts/oauth_login.py
```

刷新 access token：

```bash
python scripts/oauth_login.py refresh
```

---

## 使用说明

以下均在**项目根目录**执行，路径均为 **Linux 风格**（`~` 表示家目录）。

### 命令行上传（`upload_to_sharing.py`）

```bash
# 上传整个目录（远端默认为 Sharing/<本地文件夹名>/…）
python scripts/upload_to_sharing.py --local ~/data/myproject

# 指定 Sharing 下的子目录作为远端根
python scripts/upload_to_sharing.py --local ~/data/myproject --remote-subpath backup2026

# 上传单个文件
python scripts/upload_to_sharing.py --local ~/Pictures/photo.webp

# 单文件指定远端相对路径（须含文件名）
python scripts/upload_to_sharing.py --local ~/Pictures/photo.webp --remote-path cards/out.webp

# 仅打印映射，不实际上传
python scripts/upload_to_sharing.py --local ~/data --dry-run
```

### 命令行下载（`download_from_sharing.py`）

```bash
# 递归下载整个 Sharing 根到本地目录
python scripts/download_from_sharing.py --local ~/Downloads/pan-out

# 只下载 Sharing 下某一子目录
python scripts/download_from_sharing.py --remote-subpath backup2026 --local ~/Downloads/pan-out

# 下载单个网盘文件（路径相对于 Sharing，须含文件名）
python scripts/download_from_sharing.py --remote-file cards/photo.webp --local ~/Downloads/pan-out

# 仅列出将下载的路径
python scripts/download_from_sharing.py --remote-subpath cards --local ~/out --dry-run
```

`--remote-file` 与 `--remote-subpath` 不要同时使用。

### TUI（`nnnbaidu`）

```bash
# 上传模式：从当前目录起浏览本地，选中后上传
python scripts/nnnbaidu.py
python scripts/nnnbaidu.py ~/data --remote-subpath backup

# 下载模式：浏览网盘 Sharing，选中后下载到本地
python scripts/nnnbaidu.py --download
python scripts/nnnbaidu.py --download --download-dir ~/Downloads/pan-out
```

项目根目录提供 bash 包装脚本（会优先使用项目内 `.venv/bin/python`）：

```bash
chmod +x nnnbaidu
./nnnbaidu ~/data
./nnnbaidu --download --download-dir ~/Downloads/pan-out
```

快捷键与详细行为见 [scripts/README.md](scripts/README.md)。

### 演示脚本

```bash
python demo/userinfo.py
```

（示例内 token 需自行替换为有效值。）

---

## 仓库结构

```text
baidupan-tools/
├── openapi_client/              # OpenAPI 生成的 SDK
├── scripts/
│   ├── baidu_sharing_lib.py     # Sharing 上传/下载封装
│   ├── oauth_login.py
│   ├── upload_to_sharing.py
│   ├── download_from_sharing.py
│   ├── nnnbaidu.py
│   ├── baidu_config.example.py  # 配置模板（可提交）
│   ├── baidu_config.py          # 本地配置（gitignore，勿提交密钥）
│   └── README.md                # 脚本参数与排错详解
├── demo/
├── requirements.txt
├── nnnbaidu                     # TUI 启动脚本
└── README.md
```

---

## 更多文档与安全

- **参数组合、进度条、`--workers`、TUI 快捷键、常见 errno：** [scripts/README.md](scripts/README.md)
- **开放平台接口说明：** 以百度网盘开放平台官方文档为准。
- **安全：** 勿在 Issue、截图或公开仓库中泄露 `CLIENT_SECRET`、`ACCESS_TOKEN`、`REFRESH_TOKEN`；若曾泄露，请在控制台轮换密钥并重新授权。

### 许可证说明

仓库含 OpenAPI Generator 生成的 `openapi_client` 代码；使用须遵守百度开放平台条款及生成代码、依赖库的许可。若根目录未提供 `LICENSE`，以子项目与依赖包声明为准。
