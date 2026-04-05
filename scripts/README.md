# 百度网盘 Sharing 脚本使用说明

基于官方 OpenAPI SDK（`openapi_client`），在应用目录下的 **`Sharing`** 子目录中上传、下载文件。  
网盘上的根路径为：`{PAN_APP_ROOT}/Sharing/...`，其中 `PAN_APP_ROOT` 须与开放平台里「申请接入的产品名称」对应，一般为 **`/apps/你的产品目录名`**。

---

## 一、环境准备

### 1. Python 与依赖

在项目根目录执行：

```bash
pip install -r requirements.txt
```

依赖包括：`urllib3`、`python-dateutil`（SDK 需要）。

### 2. 配置文件 `scripts/baidu_config.py`

在 **`scripts/baidu_config.py`** 中填写（**勿将含真实密钥的文件提交到公开仓库**）：

| 变量 | 说明 |
|------|------|
| `CLIENT_ID` | 控制台 AppKey |
| `CLIENT_SECRET` | 控制台 SecretKey |
| `ACCESS_TOKEN` | 用户授权后的 access_token |
| `REFRESH_TOKEN` | 可选，用于刷新 token |
| `PAN_APP_ROOT` | 应用根路径，如 `/apps/你的产品名`（可写带或不带前导 `/`，脚本会规范化） |
| `SIGN_KEY` | 当前上传/下载脚本不使用，可留空 |

配置项**优先于**同名环境变量；若某变量在配置里为空，才会读环境变量（如 `BAIDU_ACCESS_TOKEN`、`BAIDU_PAN_APP_ROOT` 等）。

### 3. 首次获取 token

`ACCESS_TOKEN` 不能凭 AppKey/SecretKey 直接算出，需要用户浏览器授权。

```bash
# 在项目根目录
python scripts/oauth_login.py
```

按提示在浏览器登录并同意后，将终端打印的 **access_token**、**refresh_token** 写入 `baidu_config.py`。

token 过期后刷新：

```bash
python scripts/oauth_login.py refresh
```

（需已在配置或环境中填写 `REFRESH_TOKEN`。）

---

## 二、脚本一览

| 脚本 | 作用 |
|------|------|
| `oauth_login.py` | 设备码授权，获取/刷新 access_token |
| `upload_to_sharing.py` | 上传**单个文件**或**整个目录**到 `Sharing` |
| `download_from_sharing.py` | 从 `Sharing` **递归下载目录**或**下载单个文件** |
| `nnnbaidu.py` | **TUI 文件浏览器**，可视化选择文件后一键上传 |

以下命令均在**项目根目录**执行（Windows 下路径按你本机修改）。

---

## 三、`oauth_login.py`

```text
python scripts/oauth_login.py              # 设备码流程，获取 token
python scripts/oauth_login.py refresh      # 用 refresh_token 换新 access_token
python scripts/oauth_login.py -h           # 帮助
```

需已在 `baidu_config.py` 填写 `CLIENT_ID`、`CLIENT_SECRET`。

---

## 四、`upload_to_sharing.py`

将本地路径上传到 **`{PAN_APP_ROOT}/Sharing/`** 下。

### 公共参数

- **`--local`**（必填）：本地文件或文件夹路径。
- **`--dry-run`**：只打印映射，不调用接口。
- **`--no-progress`**：关闭 `tqdm` 进度条（默认开启：多文件总进度 + 每文件分片上传进度，约 4MB/片；秒传会提示无需分片）。

需安装依赖：`pip install -r requirements.txt`（含 `tqdm`）。

### 模式 A：上传整个目录

- 未指定 `--remote-subpath`：远端根为 `Sharing/<本地文件夹名>/`，目录内结构保持不变。
- 指定 `--remote-subpath`：远端根为 `Sharing/<remote-subpath>/`，其下相对路径与本地一致。

示例：

```text
python scripts/upload_to_sharing.py --local D:\data\project
python scripts/upload_to_sharing.py --local D:\data\project --remote-subpath backup2026
python scripts/upload_to_sharing.py --local D:\data\project --dry-run
```

### 模式 B：上传单个文件

| 参数组合 | 远端路径 |
|----------|----------|
| 仅 `--local 文件` | `Sharing/<本地文件名>` |
| `--local 文件` + `--remote-subpath 子目录` | `Sharing/<子目录>/<本地文件名>` |
| `--local 文件` + `--remote-path 相对路径` | `Sharing/<相对路径>`（须含文件名，如 `cards/a.webp`） |

注意：**`--remote-path` 仅用于单文件**；不要与 `--remote-subpath` 同时使用。目录上传时不要使用 `--remote-path`。

示例：

```text
python scripts/upload_to_sharing.py --local D:\a.webp
python scripts/upload_to_sharing.py --local D:\a.webp --remote-subpath cards
python scripts/upload_to_sharing.py --local D:\a.webp --remote-path cards/重命名.webp
```

---

## 五、`download_from_sharing.py`

从 **`{PAN_APP_ROOT}/Sharing/`** 下载到本地。

**不要同时使用 `--remote-file` 与 `--remote-subpath`。**

### 模式 A：递归下载目录

- 不传 `--remote-subpath` 或传空：从 **整个 Sharing 根** 递归下载所有文件。
- `--remote-subpath 子目录`：只下载 `Sharing/<子目录>/` 及其子文件夹中的文件。

**`--local`**：本地保存根目录，会保持相对子路径。

示例：

```text
python scripts/download_from_sharing.py --local D:\out
python scripts/download_from_sharing.py --remote-subpath backup2026 --local D:\out
python scripts/download_from_sharing.py --remote-subpath cards --local D:\out --dry-run
```

### 模式 B：下载单个文件

- **`--remote-file`**：`Sharing` 下的相对路径，**必须含文件名**（可用 `/` 或 `\` 写路径）。须与网盘里的**完整文件名**一致（含中文、点号等）；若报错，终端会列出该目录下实际文件名供核对。

**`--local`**：

- 若路径是**已存在的目录**，或以 `\` / `/` **结尾**：保存为 **`<该目录>/<网盘上的文件名>`**。
- 否则视为**完整本地文件路径**（父目录不存在时会自动创建）。

示例：

```text
python scripts/download_from_sharing.py --remote-file cards/HTML.webp --local D:\out
python scripts/download_from_sharing.py --remote-file cards/HTML.webp --local D:\save\new.webp
python scripts/download_from_sharing.py --remote-file cards/HTML.webp --local D:\out --dry-run
```

---

## 六、`nnnbaidu.py` — TUI 文件浏览器（上传 & 下载）

类似 [nnn](https://github.com/jarun/nnn) 的终端文件浏览器，支持**上传**（浏览本地 → 上传到网盘）和**下载**（浏览网盘 → 下载到本地）两种模式。

### 启动方式

```bash
# 上传模式（默认）
python scripts/nnnbaidu.py                            # 浏览当前目录
nnnbaidu ~/data --remote-subpath backup               # 指定起始目录 + 远端子路径
./nnnbaidu                                            # 使用 shell 入口脚本

# 下载模式
python scripts/nnnbaidu.py --download                 # 浏览网盘 Sharing 目录
nnnbaidu --download --download-dir ~/out              # 预设下载路径

# 加入 PATH 全局使用
ln -s "$(pwd)/nnnbaidu" ~/.local/bin/nnnbaidu
```

### 上传模式快捷键

| 按键 | 功能 |
|------|------|
| `j` / `↓`　`k` / `↑` | 上下移动 |
| `h` / `←` / `Backspace` | 返回上级目录 |
| `l` / `→` / `Enter` | 进入目录 |
| `Space` | 选中 / 取消选中（光标自动下移） |
| `a` | 全选 / 取消全选 |
| `u` | 开始上传已选项 |
| `r` | 设置远端子路径（`Sharing/` 之下） |
| `.` | 显示 / 隐藏 dotfiles |
| `/` | 搜索过滤 |
| `g`/`G` `Home`/`End` `PgUp`/`PgDn` | 跳转 / 翻页 |
| `q` / `Esc` | 退出 |

### 下载模式快捷键

| 按键 | 功能 |
|------|------|
| `j`/`k` `↑`/`↓` | 上下移动 |
| `h`/`l` `←`/`→` `Enter`/`BS` | 目录导航 |
| `Space` | 选中 / 取消选中 |
| `a` | 全选 / 取消全选 |
| `d` | 开始下载已选项 |
| `p` | 设置本地下载路径 |
| `R` | 刷新当前目录（重新拉取） |
| `.` | 显示 / 隐藏 dotfiles |
| `/` | 搜索过滤 |
| `q` / `Esc` | 退出 |

### 使用流程

**上传：**
1. 运行 `nnnbaidu` 进入本地文件浏览
2. `j`/`k` 浏览，`l`/`Enter` 进入目录，`h`/`BS` 返回上级
3. `Space` 选中文件/文件夹（`*` 标记），`a` 全选
4. `r` 修改远端路径（可选），`u` 确认上传

**下载：**
1. 运行 `nnnbaidu --download` 进入网盘文件浏览
2. 同样的 `j`/`k`/`l`/`h` 导航
3. `Space` 选中要下载的文件/文件夹
4. `p` 修改下载路径（可选），`d` 确认下载

---

## 七、路径与权限说明

1. **`PAN_APP_ROOT`** 必须与控制台「产品名称」对应的 **`/apps/...`** 一致，否则会出现上传/建目录失败（如 errno 2、31064 等）。
2. 脚本中的 **Sharing** 指应用根下的子文件夹名 **`Sharing`**，与 PC 客户端里其它「共享」入口不一定是同一路径。
3. 应用未审核通过时，授权用户数、接口权限可能受限，详见开放平台文档。

---

## 八、常见问题

| 现象 | 处理方向 |
|------|----------|
| `ModuleNotFoundError: dateutil` | 执行 `pip install -r requirements.txt` |
| `请填写 ACCESS_TOKEN` | 先运行 `oauth_login.py` 或手动写入配置 |
| 建目录 / 上传 errno=2、31064 | 检查 `PAN_APP_ROOT` 是否为正确的 `/apps/产品名` |
| 分片上传报错与 `BytesIO` | 已在本项目 `baidu_sharing_lib` 中处理，请更新到当前脚本版本 |

---

## 九、安全建议

- 不要将含 **CLIENT_SECRET、ACCESS_TOKEN、REFRESH_TOKEN** 的 `baidu_config.py` 推送到公开 Git 仓库。
- 密钥若曾泄露，请在开放平台控制台轮换。
