# 交大助手 v0.3.0 使用指南

交大助手是个人维护的非官方工具。25 个只读工具共用一个本地服务，可以只授权自己需要的站点。每位使用者应使用自己的设备和学校账号。

## 首次安装

从 [GitHub Releases](https://github.com/wind-drift/sjtu-assistant/releases) 下载名称带有系统和 x64 的 ZIP，先完整解压到固定的个人目录。请使用普通用户，避免把解压目录放在公共共享盘中。首次联网下载需要一些时间。

| 系统 | 安装一次 | 日常使用 |
| --- | --- | --- |
| Windows x64 | 选择「全部解压」，双击 install.cmd，等待 Setup complete | 双击 sjtu.cmd |
| Linux x64 桌面 | 在解压目录运行 `sh install.sh` | 在同一目录运行 `./sjtu` |

安装会优先复用可用的 uv 或完整 Python 3.12。需要时从 PyPI 获取固定版本的 uv，核对 SHA256 后在本目录准备 Python。程序会创建 .venv 和 .runtime，并安装带哈希校验的 Python 依赖、Playwright Chromium、Tesseract 引擎以及简体中文和英语识别包。不会安装全局 Python、修改系统 PATH 或设置开机自启。

- Linux 建议 Ubuntu 24.04 桌面，需 curl 或 wget、sha256sum、unzip 或 Python 3，以及已解锁的 Secret Service 桌面钥匙串。使用 Wayland 时优先调用原生显示插件。精简系统可能还需要 libegl1、libgl1、libxcb-cursor0 和 Playwright 所提示的系统库。
- Windows 使用系统 PowerShell 及当前用户的 DPAPI。双击启动时请保留启动窗口。若下载失败，检查能否连接 PyPI、GitHub 和 Playwright 下载站后重试。
- 只用社区模块时，可在终端给安装命令附加 `--skip-browser`。暂时跳过语言包可附加 `--skip-ocr`。稍后可重新运行完整安装或按下文补装。
- 语言包来自 [tessdata_fast 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0)，首次设置隧道时可按需下载 [OpenAI tunnel-client](https://github.com/openai/tunnel-client/releases/tag/v0.0.23)。下载前已在程序中固定文件校验值，校验失败时不会使用下载内容。

## 站点授权

| 站点 | 本机操作 |
| --- | --- |
| Canvas 和教务网 | 选「登录 Canvas 和教务网」或单站登录，在专用浏览器中完成 jAccount 认证，等待逐站验证 |
| 水源 | 点「授权」，确认页面只申请 read，粘贴页面返回的 encrypted payload 到本机授权框 |
| 选课社区 | 点「授权」，在[个人密钥页](https://course.sjtu.plus/api-key)创建密钥，粘贴到本机授权框 |

「未检查」表示还没有发起在线验证。「已保存」表示授权已写入本机。点「在线检查四站」核对账号状态。「需登录」可通过对应按钮重新授权。「待复查」还可能由网络、钥匙串或站点异常引起。

**会话复用** 只适合私人电脑。勾选后通过窗口重新登录，程序可以在已授权站点尝试恢复会话。取消勾选将清除统一会话，已有站点登录仍保留。过期时可能需要重新认证。

## 连接客户端

### DeepSeek Harness（Windows x64）

按 [DSH 专用指南](https://github.com/wind-drift/sjtu-assistant/tree/main/integrations/dsh-windows)运行该目录的 `Install.cmd`。开始菜单里的「交大助手」管理站点授权，「DeepSeek Harness - 交大助手」启动本机对话页面。已在同一 Windows 用户下完成的交大助手 v0.3.0 授权可继续使用。DSH 使用独立配置，无需添加到 Codex 或创建 ChatGPT 隧道。

### 本机 Codex 与其他客户端

如果已安装可从终端运行的 Codex CLI，点「本机连接 → 添加到 Codex」。重启 Codex 并新建对话。其他支持 stdio 的 MCP 客户端可以点「复制配置」，将 sjtu_community 条目合并到原有 mcpServers 中。复制内容包含本机路径，请勿公开。

需要详细的中文查询规则时，可将包内的 skill/SKILL.md 复制到个人 Codex 目录的 skills/sjtu-community/SKILL.md。此步骤可选。

### 个人 ChatGPT

本地 Codex 无需隧道。ChatGPT 远程连接需要本人有权创建个人隧道和添加应用。若平台没有相关选项，请使用本机客户端。

![个人 ChatGPT 隧道向导](https://raw.githubusercontent.com/wind-drift/sjtu-assistant/v0.3.0/docs/chatgpt.png)

1. 在助手的「ChatGPT」页打开[隧道管理](https://platform.openai.com/settings/organization/tunnels)和[运行密钥管理](https://platform.openai.com/settings/organization/api-keys)，按 [OpenAI 官方指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels/)准备自己的 Tunnel ID 和运行密钥。
2. 点「配置」并在本机表单填写，避免使用管理员密钥。已有 tunnel-client 时会复用，否则会下载并校验官方客户端。配置只需完成一次。
3. 点「启动」，保持电脑在线。进程运行只代表客户端已启动，还需在 [ChatGPT 应用设置](https://chatgpt.com/#settings/Connectors)中添加仅本人可用的应用，选择该隧道的 main 通道并查看工具清单。
4. 在 ChatGPT 新对话中测试「只验证 Canvas 是否已登录，不返回个人资料」。若系统支持托盘，可点「收起到托盘」保持进程。关闭助手窗口或点「停止」会结束本窗口启动的隧道。下次需要使用时重新启动即可。

### 提醒和版本

「设置与检查」支持手动检查更新、运行环境自检、补装中英文语言包。启用自动更新检查后，启动时只向 GitHub 查询版本，程序不会自行覆盖安装。授权提醒开启后，运行期间每小时检查四站，已确认的授权变为需登录时显示提示。网络异常标记为待复查。托盘和通知的可见性取决于桌面环境。

## 隐私与使用边界

- 站点凭据和统一会话保存在本机。Linux 的长期凭据由系统钥匙串保护，Canvas 会话和待确认的水源请求使用个人受限文件。Windows 凭据由当前用户的 DPAPI 保护。
- Linux 状态目录默认是 `~/.local/state/sjtu-assistant-community`，可由 XDG_STATE_HOME 改变父目录。Windows 使用 `%LOCALAPPDATA%\sjtu-assistant-community`。
- 连接到本服务的客户端都能以你已保存的身份查询。查询结果会交给所用客户端或模型服务。只连接可信客户端，切勿共享私人隧道、密钥、Cookie、配置、授权链接或已安装的目录。对外分发请使用原始 ZIP。
- 只读工具不提交作业、不选退课、不发帖或发信。课堂录制仅查询元数据和已有字幕。跨站联查会将公开课号或课名发送到两个社区，勿夹带学号或成绩。识别扫描件时应抽查原文，尤其是公式、多栏讲义、图表和截止时间。

## 升级与卸载

**从 v0.2.0 升级**　关闭旧客户端和隧道。换目录安装前，在旧目录执行 `codex-remove` 移除旧注册。如有个人隧道，先确认自己能够重新配置运行密钥，再执行 `tunnel-remove`。将新版独立解压安装，然后重新注册和配置隧道。同一系统用户默认沿用分发版的四站授权，正常升级不需要执行 logout。早期个人定制版使用独立的注册和凭据，不自动导入。

**完全卸载**　关闭所有连接和隧道，移除客户端注册，执行 `logout`，已配置个人隧道时再执行 `tunnel-remove`。在各网站和平台撤销不用的授权及运行密钥。最后删除解压目录、专属状态目录和手动复制的说明文件。其他程序可能共用浏览器缓存，卸载时无需删除它。

## 备用文字菜单与排障

在解压目录打开终端。以下命令在 Linux 前加 `./sjtu `，在 Windows 前加 `.\sjtu.cmd `。例如 `./sjtu menu` 或 `.\sjtu.cmd menu`。

| 命令 | 功能 |
| --- | --- |
| `menu` / `gui` | 切换文字菜单或图形窗口 |
| `doctor` | 自检四站工具接口、Chromium 和 OCR，不能代替在线授权检查 |
| `browser-install` / `ocr-install` | 补装浏览器或识别资源 |
| `login` / `login --remember` | 联合登录，后者同时开启会话复用 |
| `login canvas` / `login jw` / `login shuiyuan` / `login jcourse` | 单独登录或授权 |
| `verify` | 在线检查四站，可追加上述单个站点名称 |
| `codex-add` / `codex-remove` / `config` | 注册、移除或输出本机配置 |
| `tunnel-install` / `tunnel-setup` / `tunnel-start` | 按顺序准备个人隧道，在终端前台运行 |
| `tunnel-remove` | 删除本机隧道配置和运行密钥 |
| `forget` / `logout` | 仅清除统一会话，或清除四站本机授权和统一会话 |

开发者使用独立环境的 Python 执行 `-B tests/check.py` 和 `-B tests/desktop.py`。需要测试真实隧道客户端初始化时，可设置 SJTU_TEST_TUNNEL=1，使用测试数据生成临时配置。测试不会创建远程隧道。
