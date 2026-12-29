# astrbot_plugin_pairedlocal · v0.4.6 Beta

点一下 Windows 桌宠，就能和这台电脑上的 AstrBot 聊天。可以独立使用，也可以配对自己的一个官方 QQ 机器人私聊，接着同一段对话聊。

**[下载测试版](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/tag/v0.4.6-beta.1)** · [插件 ZIP](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.6-beta.1/astrbot_plugin_pairedlocal.zip) · [Windows x64 客户端（未签名）](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.6-beta.1/GovernorDesk-0.4.6-win-x64.exe) · [客户端源码](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.6-beta.1/GovernorDesk-Client-0.4.6-source.zip) · [SHA-256](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.6-beta.1/SHA256SUMS.txt)

这是社区测试版，未提交 AstrBot 插件市场。窗口中显示的「大总督」和首版涂鸦形象均为暂用。

## 第一次使用

1. 准备 Windows x64、.NET Framework 4.x WPF 和原版 **AstrBot 4.30.5**（Python ≥ 3.12）。启用原生运行时并配置文字模型。桌宠和宿主需在同一台电脑、同一个可信 Windows 用户下运行，各开一份。模型、记忆和语音服务可能收费。
2. 从上方下载插件 ZIP、客户端和校验表。用 PowerShell 运行 `Get-FileHash -Algorithm SHA256 -LiteralPath '.\GovernorDesk-0.4.6-win-x64.exe'`，同样核对 ZIP。客户端未签名，请勿绕过系统保护。也可以解压客户端源码，检查后在源码根目录运行 `.\client\build.ps1` 自行编译。
3. 在 AstrBot 插件管理中选择「从文件安装」，上传 `astrbot_plugin_pairedlocal.zip` 并启用。若宿主限制来源，只授权需要的本机来源 `desktop_only:FriendMessage:local_session`。请保留全局白名单，不授予管理权限。
4. 运行客户端，点「不绑定 · 独立聊天」，输入文字后点发送。回车换行。再次选择独立聊天可延续宿主会话，客户端不会下载旧气泡。点击桌宠收起或展开，拖动可移动，右键退出。

独立聊天无需 QQ 或 LivingMemory。两种模式有各自的历史，长期记忆是否跨会话召回由宿主配置决定。

## 可选的 QQ 私聊配对

需要[官方 QQ WebSocket 适配器](https://docs.astrbot.app/platform/qqofficial/websockets.html)、LivingMemory 2.18.1 和已有当前会话的本人机器人私聊。只支持一个官方私聊。两端须用同一配置档案，开启本插件及 LivingMemory。绑定聊天仅接受兼容的 Gemini 或 OpenAI Chat Completions 配置，工具、强制唤醒前缀或自动模型回退等配置可能阻止绑定。

1. 点「绑定 QQ」，选择机器人实例，输入完整私聊 UMO（`实例名:FriendMessage:会话标识`）。可从宿主会话信息取得。
2. 核对目标后获取配对口令，在 120 秒内只向对应机器人私聊发一次口令。请勿分享口令、截图或日志。绑定最长有效 30 天，换目标前先解除。
3. 桌宠使用本地来源与已授权的私聊共享当前上下文。**同步默认关闭**。勾选后，机器人只尝试将本轮回复发回该私聊，不代个人 QQ 发送输入，不搬运全部 QQ 消息。一次处理一条，遇到未知结果请核对私聊，切勿补发。

独立模式仅支持文字。绑定模式下，具备相应能力的 Gemini 模型可以接收一张 PNG/JPEG 或一段已有的单声道 PCM16 WAV（单文件不超过 1 MiB）。附上文字并确认后才提交，客户端不会录音。输入附件不直接转发到 QQ，回复可能复述输入。附件和对话可能由宿主或服务商留存。

## 外形、隐私和退出

- 首次运行已内置六种动作。退出后，将可信的 `avatar.png` 放在本机固定磁盘上的 EXE 旁，重开即可覆盖。图片最大 4 MiB，宽高各不超过 2048 像素。普通 PNG 静态显示，1152 × 1248 专用于六列六行的 36 帧动作表。移走文件后重开恢复默认。
- 本地通信通过 Windows 当前用户 DPAPI 保护的文件完成，不新增监听端口。请勿分享 `%LOCALAPPDATA%\GovernorDesk\PairedLocal` 下的状态或任何真实会话标识。同一系统用户下的软件属于信任边界。
- 待本轮结束后退出。草稿只保留在内存中，退出会丢弃。卸载前先在桌宠解除绑定并确认成功。解绑不会删除宿主历史或撤回已提交的消息。

## 验证进度

本版已在隔离桌面验证六种动作、草稿保留和自定义外形，并在原版隔离宿主验证插件安装及卸载。此前版本已验证独立会话和 QQ 文字回复。相同的图片发送代码用一张固定测试图完成了真实上传和消息受理。手机端最终显示待确认，模型生成图和真实语音尚未验收。

## 许可

本仓库插件代码采用 [AGPL-3.0-or-later](LICENSE)。Copyright © 2026 BAsComahh。插件依赖独立安装的 AstrBot 和 [Python 软件包](requirements.txt)，依赖项各自适用原许可。

独立 Windows 客户端代码采用 MIT。内置图标和 36 帧角色图集只获准随客户端和配套源码使用和分发，不能据此单独分发或用于其他项目。详见[客户端与素材许可](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.6-beta.1/CLIENT-LICENSE.txt)。
