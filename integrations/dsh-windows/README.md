# 用 DeepSeek Harness 查询交大网站

这套脚本适用于 Windows x64。它在本机运行 [DeepSeek Harness（DSH）](https://github.com/deepseek-ai/deepseek-harness) 的浏览器界面，通过标准输入输出连接交大助手的 25 个只读工具。每位同学都使用自己的 Windows 用户、交大账号和 DeepSeek 账号。无需安装 GPT、Codex 或配置隧道。

## 首次安装

1. [下载 Windows x64 一键安装包](https://github.com/wind-drift/sjtu-assistant/releases/download/v0.3.0/SJTU-DSH-Windows-x64.zip)，全部解压到个人目录，打开含 `Install.cmd` 的文件夹。[SHA-256 校验文件](https://github.com/wind-drift/sjtu-assistant/releases/download/v0.3.0/SJTU-DSH-Windows-x64.zip.sha256)可用于核对下载是否完整。
2. 核对来源后用普通用户双击本目录下的 **Install.cmd**。如果使用仓库源码，请进入 `integrations\dsh-windows` 目录运行脚本。安装成功会显示 `SJTU status connected tools 25` 和 `SJTU local tool call OK`。这一步会实际调用 Canvas 本地菜单，无需模型或交大账号。
3. 在弹出的「交大助手」里点「登录 Canvas 和教务网」，在专用浏览器完成 jAccount 登录。水源和选课社区可分别授权，详见[站点授权](https://github.com/wind-drift/sjtu-assistant/blob/main/GUIDE.md#站点授权)。只授权想使用的网站即可。
4. 从 Windows 开始菜单打开 **DeepSeek Harness - 交大助手**，保留启动窗口。浏览器打开本机页面后，按提示登录 DeepSeek 或在本机输入自己的 API Key。可用模型、额度与费用以 DeepSeek 账号为准。
5. 在新对话里输入「请用 sjtu_community 查询选课社区的线性代数，列出一条结果和原链接」。如果只授权了 Canvas，可以问「请用交大助手列出未来七天截止的 Canvas 作业，按上海时间排序并附原链接」。核对工具名称再批准调用。

脚本固定使用交大助手 Windows 试用版 0.3.0、Node.js 24.24.0 和 DSH 0.3.0-rc.5，校验前两项的压缩包摘要，并用 npm 锁文件安装 DSH。首次安装需要访问 GitHub、PyPI、Playwright、nodejs.org 和 npm。脚本不替换系统 Node.js，不修改全局 PATH，也不设置开机自启。

## 使用和排查

- **检查授权**　双击本目录的 `Check.cmd`，它通过独立的 DSH Web 测试实例检查四站状态，只输出检查结果。未授权的网站会显示 `NOT VERIFIED`，不影响其他网站。检查不调用模型。授权失效时从开始菜单打开「交大助手」重新登录。
- **启动和停止**　日常用开始菜单启动，监听地址为 `127.0.0.1:3080`。关闭网页后服务可能还在运行。在启动窗口按 Ctrl+C 可停止。若端口被占用，先检查是否已经启动了 DSH。
- **下载或策略报错**　确认网络后可以重新运行安装。若 Windows 阻止脚本执行，请核对文件来源和脚本内容，遵循设备管理员的执行策略。不要全局关闭安全设置。
- **已有配置**　脚本使用独立的 Web 配置，不改其他 DSH 配置。已有非空配置且未找到交大助手时会停止，保留原文件。可检查下方目录中的 `profiles\web\cordis.patch.yml`。运行期间请勿重复安装。
- **水源附件**　代理的 Fake-IP 模式可能影响连接，部分图片和附件也需要在本机核验存储域名。安装包不会额外放行存储域名。读取受限时可按原帖链接查看。

## 隐私与卸载

DSH 处于[开发预览阶段](https://github.com/deepseek-ai/deepseek-harness/blob/master/SAFETY.md)，自身具有文件和命令操作能力。建议使用专用工作区，按需批准操作。交大查询结果可能进入聊天记录和模型服务。请勿向对话发送密码、Cookie、API Key 或授权返回值。分享时只发项目链接或原始安装包，不要共享本机启动链接、已安装目录或配置。

| 位置 | 用途 |
| --- | --- |
| `%LOCALAPPDATA%\Programs\SJTU-DSH` | DSH、独立 Node.js 和启动脚本 |
| `%LOCALAPPDATA%\SJTU-DSH` | DSH 的设置、凭据和会话 |
| 「文档」下的 `SJTU-DSH` | 默认工作目录 |
| `%LOCALAPPDATA%\Programs\SJTU-Assistant-0.3.0-Windows-x64` | 交大助手 |
| `%LOCALAPPDATA%\sjtu-assistant-community` | 同一 Windows 用户下各客户端共享的交大助手授权 |

卸载 DSH 前先退出账号、停止服务并备份工作文件，再删除专用 DSH 程序、设置和快捷方式。其他客户端仍在使用交大助手时请保留助手和站点授权。完全移除助手请参照[升级与卸载](https://github.com/wind-drift/sjtu-assistant/blob/main/GUIDE.md#升级与卸载)。

## 维护和测试

在本目录运行 `powershell.exe -NoProfile -File .\setup.ps1 -CheckOnly` 会安装依赖、初始化独立配置并测试本地调用，跳过开始菜单和 GUI。用 `Check.cmd` 单独测试实际授权。脚本只配置 DSH Web，命令行 headless 是独立的配置，不能直接沿用 Web 的 MCP 注册。

从仓库根目录运行 `python tools/package_dsh.py dist` 可生成仅含本目录分发文件的安装包。更新 DSH 版本时请同步检查 npm 锁文件、Web 配置和自检脚本使用的 DSH 启动接口。
