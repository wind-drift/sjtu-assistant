# 交大助手 · SJTU Assistant

在 DeepSeek Harness、Codex、ChatGPT 或其他 MCP 客户端里查交大课表、作业和课程评价。四个站点按需授权，查询使用你自己的账号。个人维护的非官方项目。

**想用 DeepSeek？** Windows x64 用户可以直接看[交大助手与 DeepSeek Harness 安装指南](https://github.com/wind-drift/sjtu-assistant/tree/main/integrations/dsh-windows)。安装脚本会同时准备助手和 DSH，无需 GPT、Codex 或个人隧道。

**[下载 Windows x64 试用版](https://github.com/wind-drift/sjtu-assistant/releases/download/v0.3.0/SJTU-Assistant-0.3.0-Windows-x64.zip)**　·　**[下载 Linux x64 版](https://github.com/wind-drift/sjtu-assistant/releases/download/v0.3.0/SJTU-Assistant-0.3.0-Linux-x64.zip)**　·　[安装与授权指南](GUIDE.md)　·　[版本记录和校验文件](https://github.com/wind-drift/sjtu-assistant/releases)

![交大助手桌面版的四站授权界面](https://raw.githubusercontent.com/wind-drift/sjtu-assistant/v0.3.0/docs/home.png)

## 第一次使用

完整解压到个人目录后，固定文件夹位置。首次安装需要联网，安装程序会准备 Python 3.12、Chromium 和中英文识别资源。无需预装 Python 或单独安装 Tesseract。

| 系统 | 安装 | 打开桌面助手 |
| --- | --- | --- |
| Windows x64 | 双击 `install.cmd` | 双击 `sjtu.cmd` |
| Linux x64 桌面 | 在解压目录运行 `sh install.sh` | 运行 `./sjtu` |

1. 在「站点授权」登录自己需要的站点，点击「在线检查四站」确认。只使用部分站点也可以。
2. 在「本机连接」添加到 Codex 或复制其他客户端的 MCP 配置。接入 ChatGPT 请使用「ChatGPT」页的个人隧道向导，需要相应账号权限。
3. 重启客户端并新建对话，试试「列出 Canvas 上未来七天截止的作业，按上海时间排序，附原链接」。

**从 v0.2.0 升级** 请先看[迁移步骤](GUIDE.md#升级与卸载)。桌面版可以在支持系统托盘的环境中后台运行，自动检查更新和授权失效提醒默认关闭。Windows 仍标为试用版，真实校园账号登录与个人 ChatGPT 连接需要使用者独立验证。

## 可以查什么

| 站点 | 示例 |
| --- | --- |
| [Canvas](https://oc.sjtu.edu.cn/) | 查作业要求、公告、课件和个人反馈，在课堂录制的已有字幕中定位关键词 |
| [教务网](https://i.sjtu.edu.cn/) | 查课表和考试安排，对照 Canvas 公告确认调课信息 |
| [水源社区](https://shuiyuan.sjtu.edu.cn/) | 按关键词搜索普通论坛帖子，查看楼层、图片与附件 |
| [选课社区](https://course.sjtu.plus/) | 按课程或教师查评价、开课学期和评分变化 |

共 25 个只读工具。用公开课号或课名联查水源和选课社区时，两站都会收到搜索词。不要把学号、成绩或其他个人信息写进搜索词。助手不选退课、不提交作业、不发帖或发信。

## 隐私与反馈

每个人独立安装并在自己的电脑上完成授权。凭据保存在本机，查询结果会交给你连接的客户端或模型服务。不要公开自己的隧道或共享已登录的实例。

反馈问题时，请说明系统、版本、操作步骤及脱敏后的错误提示。请勿把密码、Cookie、密钥、授权链接、个人课表或成绩截图发到公开 Issue。

## 浏览源码

- [统一入口](app/cli.py) 和 [工具分发](app/gateway.py)
- [登录流程](app/login.py) 和 [本机凭据存储](app/common.py)
- 站点适配代码 · [Canvas](app/sjtu_canvas/) / [教务网](app/jw/) / [水源](app/shuiyuan_readonly/) / [选课社区](app/jcourse/)
- [工具清单](app/catalog.json) 和 [离线测试](tests/check.py)
