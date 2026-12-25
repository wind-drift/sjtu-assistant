# 交大助手 0.2.0 · 个人只读版

在 Codex、支持本地 MCP 的客户端或自己的 ChatGPT 中查询上海交通大学 Canvas、教务网、水源社区和选课社区。共 25 个只读工具，包括按课号联查两个社区。仅使用本人已有的访问权限。这个项目由个人维护，未获学校官方背书。

**第一次使用，先安装，再打开中文菜单。** 每人用自己的电脑和账号。只转发原始 ZIP，勿转发已安装的目录、凭据、授权链接、隧道配置或私人连接。

## 1　按系统安装

这是需要联网安装的源码包。完整解压到个人目录，固定位置后再安装。安装程序在解压目录创建独立环境 `.venv`，按文件哈希检查 Python 依赖，另行下载 Chromium。安装阶段不需要学校账号。不要使用管理员或 root 身份。

### Windows x64

1. 准备 [Python 3.12 64 位](https://www.python.org/downloads/release/python-31210/)（Windows installer 64-bit，保留 pip 和 Python Launcher），或使用已安装的 [uv](https://docs.astral.sh/uv/getting-started/installation/)。有 uv 时会优先使用它获取 Python 3.12。
2. 在资源管理器中选择「全部解压」。打开解压后的文件夹，双击 **install.cmd**。等到显示 Setup complete。
3. 双击 **sjtu.cmd**。日后登录、检查和配置都用这个菜单。若提示找不到 Python，重开窗口后检查 `py -3.12 --version` 或 `uv --version`。

Windows 版为试用版。已在 Wine 中用 Windows 版 Python 及依赖验证四个模块、MCP 通信、加密存取及离线测试。尚未在原生 Windows 上验证双击安装、浏览器登录、Codex 和 ChatGPT 隧道全流程。

### Linux x64

使用有桌面环境的 Linux，建议 Ubuntu 24.04。准备 uv 或 Python 3.12（含 venv、pip），并解锁支持 Secret Service 的桌面钥匙串，例如 GNOME Keyring。进入解压后的目录执行

```sh
sh install.sh
./sjtu
```

如提示浏览器缺少系统库，请根据 Playwright 的提示安装所缺的系统依赖。只用两个社区时可以运行 `sh install.sh --skip-browser` 或在 Windows 终端运行 `.\install.cmd --skip-browser`。之后可用 `browser-install` 补装。图片文字识别可选装 Tesseract 并配置中英文语言包。

## 2　用自己的账号授权

选择菜单 **1** 查看模块。四个 OK 表示本机工具能加载。只需要授权想用的站点，互不要求。涉及学校认证的操作由本人在专用浏览器窗口完成。

| 菜单 | 可用功能 | 如何操作 |
| --- | --- | --- |
| 3 | Canvas 和教务网 | 在弹出的浏览器完成 jAccount 登录，等待分别验证。首次默认不长期缓存统一登录会话 |
| 4 | 可选的会话复用 | 仅在私人设备上选用。会尝试恢复已登录的站点，过期时仍可能需要重新验证。选 11 可关闭 |
| 5 | 水源社区 | 在本人浏览器中检查申请仅含 read 权限，确认后把页面返回的 encrypted payload 粘贴到本机终端 |
| 6 | 选课社区 | 在[个人密钥页](https://course.sjtu.plus/api-key)创建自己的 API 密钥，粘贴到本机终端 |
| 7 | 在线检查 | 核对四站授权。未开通的站点会提示登录，不妨碍其余站点 |

终端隐藏输入时，粘贴后直接回车即可。不要向聊天窗口、群聊或他人提供密码、验证码、Cookie、密钥或授权结果。

## 3　选择一个使用入口

**Codex**　已安装且能在终端运行 Codex CLI 时，选 **2** 注册 `sjtu_community`。重新打开 Codex 并新建对话。可选将包内 `skill/SKILL.md` 复制到个人 Codex 目录下的 `skills/sjtu-community/SKILL.md` 以添加中文使用说明。默认 Codex 目录在用户主目录的 `.codex` 中。

**其他本地客户端**　选 **8** 生成适配本机的 JSON。将其中的 `sjtu_community` 条目合并到支持标准输入输出（stdio）的 MCP 客户端配置，保留原有服务。注册后不要移动解压目录。

**ChatGPT（可选）**　ZIP 不能直接上传安装。需由使用者自行创建私人连接。账号或工作区须具备相应的连接和隧道权限。仅使用本地客户端可跳过这一步。

1. 按 [OpenAI 安全 MCP 隧道指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels/)操作，从[官方发行页](https://github.com/openai/tunnel-client/releases/latest)安装对应系统的 tunnel-client，确认终端能执行 `tunnel-client --help`。
2. 在[个人平台](https://platform.openai.com/settings/organization/tunnels)创建自己的隧道，准备具备所需权限的运行密钥。在菜单选 **9**，输入本人 Tunnel ID 和运行密钥。不要输入管理员密钥。
3. 选 **10** 启动，保持电脑在线、终端运行。在 [ChatGPT 应用设置](https://chatgpt.com/#settings/Connectors) 按官方指南添加仅本人使用的连接，选择该隧道的 `main` 通道并检查工具清单。若看不到相关选项，请使用本地入口。
4. 关闭隧道窗口后远程查询会停止。每次需要重新连接时只选 **10**。本包不会安装后台自启动服务。

**隐私边界**　所有连接到这一实例的客户端都会以这台电脑保存的同一组身份查询。只连接可信客户端，不要把隧道、已连接的应用或本机服务开放给其他人。被查询到的课表、成绩、附件等内容会作为工具结果发送给所用客户端或模型服务。按需授权，遵守各站点对材料使用和传播的要求。

## 4　第一次提问

- “只查 Canvas，列出未来七天到期的作业，附上原始链接和上海时间。”
- “查教务网本周课表，再对照 Canvas 上的调课公告。课程号不一致的单独列出。”
- “用我提供的这门课的课号，联查选课社区和水源，按学期区分评价并附原帖。”

插件不提交作业、不选退课、不发帖或发信。录制检索只读取可访问的元数据和已有字幕。跨站联查会向两个社区发送所填的公开课名或课号，避免夹带学号、成绩或私人信息。

## 故障排查和卸载

在解压目录的终端使用下表。Windows 在命令前加 `.\sjtu.cmd `，Linux 加 `./sjtu `。例如 Windows 仅登录 Canvas 时运行 `.\sjtu.cmd login canvas`。

| 命令 | 用途 |
| --- | --- |
| `doctor` | 检查本机接口和浏览器文件。缺少可选 OCR 不影响普通查询 |
| `browser-install` | 安装或重试下载 Chromium |
| `login canvas`、`login jw` | 单独登录一个站点 |
| `verify canvas`、`verify jw`、`verify shuiyuan`、`verify jcourse` | 只在线检查指定站点 |
| `forget` | 关闭会话复用，删除 jAccount 缓存，保留各站已有授权 |
| `codex-remove` | 移除分发版在 Codex 中的注册 |
| `logout` | 清除本机四站授权和统一会话 |
| `tunnel-remove` | 移除本机隧道配置和运行密钥 |

Windows 使用当前用户的 DPAPI 保护凭据，状态目录为 `%LOCALAPPDATA%\sjtu-assistant-community`。Linux 使用桌面钥匙串保存长期密钥和统一登录会话，Canvas 会话和待确认的水源请求存放在个人状态目录的受限文件中。默认目录为 `~/.local/state/sjtu-assistant-community`，可由 XDG_STATE_HOME 指定父目录。登录失败时先确认系统钥匙串已解锁，浏览器可启动，校园网站可正常访问。

卸载时先退出连接的客户端和隧道，按使用情况移除客户端连接和注册，执行 `logout` 及已配置时的 `tunnel-remove`。在各站和平台撤销不再使用的授权和密钥。最后删除解压目录、上述专属状态目录及手动复制的说明文件。其他程序可能共用浏览器缓存，卸载时无需删除它。

开发者可在安装后执行 `.venv/bin/python -B tests/check.py` 或 `.\.venv\Scripts\python.exe -Xutf8 -B tests\check.py` 进行离线测试。测试使用模拟数据和临时目录。
