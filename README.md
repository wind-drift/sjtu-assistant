# 交大助手 · SJTU Assistant

在 Codex、ChatGPT 或其他 MCP 客户端里查交大课表、作业和课程评价。四个站点按需授权，查询使用你自己的账号。个人维护的非官方项目。

**[下载 Windows x64 试用版](https://github.com/wind-drift/sjtu-assistant/releases/download/v0.2.0/SJTU-Assistant-0.2.0-Windows-x64.zip)**　·　**[下载 Linux x64 版](https://github.com/wind-drift/sjtu-assistant/releases/download/v0.2.0/SJTU-Assistant-0.2.0-Linux-x64.zip)**　·　[安装与授权指南](GUIDE.md)　·　[版本记录和校验文件](https://github.com/wind-drift/sjtu-assistant/releases)

## 第一次使用

准备 **uv 或 64 位 Python 3.12**，将对应系统的 ZIP 完整解压到固定位置。首次安装会联网下载依赖和 Chromium。

| 系统 | 安装 | 打开中文菜单 |
| --- | --- | --- |
| Windows x64 | 双击 `install.cmd` | 双击 `sjtu.cmd` |
| Linux x64 桌面 | 在解压目录运行 `sh install.sh` | 运行 `./sjtu` |

1. 选择 **3** 登录 Canvas 和教务网，**5** 授权水源，**6** 授权选课社区。可以只开通需要的站点。
2. 选择 **7** 检查自己的授权。选择 **2** 注册到本机 Codex，或选择 **8** 生成其他客户端的 MCP 配置。
3. 重新打开客户端，新建对话试试「列出 Canvas 上未来七天截止的作业，按上海时间排序，附原链接」。

**接入 ChatGPT** 需要个人隧道和相应的账号权限。请按[连接指南](GUIDE.md)使用菜单 **9** 和 **10**。无需隧道即可在本机使用支持 stdio 的 MCP 客户端。

Windows 版已在 Wine 中验证工具加载、通信和凭据存取。原生 Windows 上的安装、浏览器登录及客户端连接仍待实测。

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
