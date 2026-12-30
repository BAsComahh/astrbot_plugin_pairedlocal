# 桌宠已随插件安装，来打开噜咪吧！

1. 关闭说明，点左侧 **扩展功能 → Rumi DeskPaw**，或点「已安装」里噜咪卡片的 **显示器图标**。
2. 点 **保存噜咪客户端 · Windows x64**。文件来自本机已安装的插件，无需访问 GitHub。
3. 双击 `Rumi-DeskPaw-0.4.10-win-x64.exe`，在聊天窗选择「不绑定 · 独立聊天」即可开始。

客户端和 AstrBot 4.30.5 需在同一台 Windows x64 电脑、同一用户下原生运行。客户端未签名，请保留系统保护，可在「启动噜咪」页面核对文件。下次直接打开已保存的 EXE。

---

# Rumi DeskPaw · 噜咪·你的 AstrBot 桌宠

嗨，我是噜咪。给我留个小桌角吧！你忙的时候我就抱着枕头打个盹，想聊天了，点我一下就好。

在 Windows 桌面上直接跟 AstrBot 聊天。可以**开一段独立对话**，也可以**接着自己的 QQ 机器人私聊往下说**。只想在电脑上看回复？保持 QQ 同步关闭就行。

**支持 OneBot v11 好友私聊。** 在 QQ 里聊到一半，回到桌面可以接着说。想在 QQ 里也看到机器人的文字回复，再打开同步开关。

**可选的在线资源**　[完整发布包 v0.4.10](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/tag/v0.4.10)　[插件 ZIP](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.10/astrbot_plugin_pairedlocal.zip) · [Windows x64 客户端（未签名）](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.10/Rumi-DeskPaw-0.4.10-win-x64.exe) · [客户端源码](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.10/Rumi-DeskPaw-0.4.10-source.zip) · [SHA-256](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.10/SHA256SUMS.txt)

[查看六种桌宠动作预览](preview.png)

> 从 v0.4.7 或更早版本升级？请先看[数据目录和升级](#数据目录和升级)。插件和客户端要一起更新，原 QQ 绑定需要重新配对。

## 第一次见面

需要同一台 Windows x64 电脑、同一个可信 Windows 用户和本机运行的 **AstrBot 4.30.5**（Python ≥ 3.12，原生运行时）。客户端需要 .NET Framework 4.x WPF。先在 AstrBot 配置可用的文字模型，模型、记忆和语音服务可能收费。暂不支持将宿主放在另一台机器或容器中。

1. **商城已安装并启用插件？按上方指引从本机保存客户端。** 手动安装时才需要另下插件 ZIP，在 AstrBot 插件管理里选「从文件安装」，上传 `astrbot_plugin_pairedlocal.zip` 并启用。
2. 客户端未签名。可在「扩展功能 → Rumi DeskPaw」的「打开前核对文件」里选取 EXE，或在下载目录用 PowerShell 运行 `Get-FileHash -Algorithm SHA256 -LiteralPath '.\Rumi-DeskPaw-0.4.10-win-x64.exe'` 对照页面上的 SHA-256。也可以检查客户端源码后，在源码根目录运行 `.\client\build.ps1` 自行编译。若宿主限制本地来源，只授权 `desktop_only:FriendMessage:local_session`，请保留全局白名单，无需管理权限。
3. 运行一份客户端，点「不绑定 · 独立聊天」。输入文字，点「发送」，回车可换行。**独立聊天无需 QQ 或 LivingMemory**，下次选择它可以接着宿主里的会话聊。客户端不下载旧气泡。
4. 点击桌宠展开或收起聊天窗，拖动可以换个桌角，右键可退出。收起半分钟后噜咪会打盹。发出消息时先思考，等回复时会敲键盘。遇到错误或结果不明时，请看面板上的具体提示。

## 数据目录和升级

- 从 v0.4.8 起，由 AstrBot 的 `StarTools.get_data_dir` 在宿主根目录下创建 `data/plugin_data/astrbot_plugin_pairedlocal`。独立设备标识、绑定、状态、请求、处理中记录和锁都放在这里。请先启用插件，再启动客户端。
- 客户端通常使用 AstrBot Desktop 的默认根目录 `%USERPROFILE%\.astrbot`。如果设置了 `ASTRBOT_ROOT`，客户端会优先使用它。自定义或源码安装可在客户端快捷方式的「目标」中，在 EXE 后追加 ` --astrbot-root "宿主根目录的绝对路径"`，明确指定包含 `data` 的文件夹，此选项优先级最高。只支持本机固定磁盘，不支持共享盘、链接或目录联接。请确保选定正确的宿主。
- 从 v0.4.8 或 v0.4.9 升级时沿用原目录，先确认请求已经结束，再退出旧客户端并成套更新。已有的有效绑定会继续校验，切换目标须先解绑。以下两步仅适用于 v0.4.7 或更早版本。
- **升级前**请在旧版确认没有处理中的请求，遇到未知结果先核对实际会话，不要重发。已绑定的用户请先在旧版解除绑定，确认成功后退出客户端，再停用旧插件。按需将旧目录 `%LOCALAPPDATA%\GovernorDesk\PairedLocal` 留作私有备份。
- **升级后**用同版客户端重新配对自己的 QQ 私聊，如有需要再开启同步。新版不会读取、复制或删除旧目录，也不会沿用旧授权或重放旧请求。请勿将旧的绑定或在途文件拷入新目录。独立模式会生成新的本机发送者标识，按发送者区分的记忆可能变化。AstrBot 的原生历史不迁移、不删除，继续使用该宿主当前选中的会话。

## 可选的 QQ 私聊绑定

要接着 QQ 聊，需要[官方 QQ WebSocket 适配器](https://docs.astrbot.app/platform/qqofficial/websockets.html)或下述 OneBot v11 适配器、LivingMemory 2.18.1 和一个已有当前会话的本人机器人私聊。本机来源和目标私聊须使用同一配置档案，并启用本插件及 LivingMemory。绑定模式支持兼容的 Gemini 或 OpenAI Chat Completions 配置。工具、强制唤醒前缀或自动模型回退等配置可能阻止绑定。

1. 点「绑定 QQ」，选择机器人实例，填入宿主会话信息里的完整私聊 UMO（`实例名:FriendMessage:会话标识`）。
2. 核对机器人和私聊，点「获取配对口令」。在 120 秒内只向对应机器人私聊发送一次口令。请勿分享口令、截图或日志。一次绑定一个私聊，最长 30 天，换目标前先解除绑定。
3. **同步默认关闭**。在绑定页勾选同步选项后，机器人会尝试将本轮回复发回这个私聊。桌宠输入保留本机来源，不会以个人 QQ 身份代发，也不会把整个 QQ 消息列表搬到电脑上。每次处理一条，结果不明请先核对私聊，切勿补发。

独立模式不会向 QQ 同步。切回同一有效绑定时会恢复原同步选择。两种模式各有自己的会话历史，跨会话的长期记忆召回范围取决于宿主和记忆插件的配置。

### OneBot v11 好友私聊（仅文字）

- 只用你本人信任并已授权的 AstrBot 内置 aiocqhttp 适配器。每个实例须独占一个启用鉴权的 Universal 反向 WebSocket 连接。使用宿主自带的 aiocqhttp 1.4.4，分离的事件和 API 连接、多账号共用同一实例、群聊和群临时私聊不支持。不要把令牌填到桌宠里。
- 从下拉列表选自己的机器人实例，填写该好友私聊的原始 UMO，末段为本人十进制用户 ID。用自己的账号在该好友私聊发一次配对口令。插件通过原有连接核对机器人登录身份，仅按该口令的消息 ID 核验原消息。需要支持 [get_login_info、get_msg、send_private_msg](https://github.com/botuniverse/onebot-11/blob/master/api/public.md)，前两项用于身份和配对，第三项用于可选同步。信任边界是已鉴权的 OneBot 实现，不能独立证明腾讯侧身份。
- 桌宠以本地普通用户来源进入已配对的宿主会话，保留同一上下文。切回独立模式后不再使用该私聊。勾选「通过 OneBot 同步机器人文字回复到 QQ」后，每轮仅同步一条纯文本机器人回复，最长 4096 个 UTF-8 字节，保留原文，不解析 CQ 码。收到有效消息编号仅说明 OneBot 已受理，手机是否显示须另行核对。回执不明会关闭同步，不会自动重发。
- 此版本不支持 OneBot 图片、语音、群聊或远程宿主。下方的图片与语音功能仅适用于官方 QQ 适配器。

## 图片、语音与可选插件

- 独立模式支持文字。官方 QQ 绑定模式下，具备对应能力的 Gemini 模型可以接收一张 PNG/JPEG 或一段已有的单声道 PCM16 WAV（8–48 kHz），单文件不超过 1 MiB。选取后附上文字并确认发送。客户端不录音。
- 回复中的受支持图片可在桌宠查看，语音可点击播放。「本次语音回复」需要宿主启用语音合成。同步范围以勾选框的文字为准，实际送达受 QQ 平台权限和媒体限制影响。输入附件不会直接转发到 QQ，回复仍可能复述输入内容。
- 绑定模式可在插件配置里单独允许上下文仪表盘 1.4.0 读取本轮上下文并统计用量，默认关闭。它的提醒只在桌宠显示。

## 给噜咪换个造型

退出客户端，把自己的 `avatar.png` 放到本机固定磁盘的 EXE 旁，再启动。移走文件并重开可恢复内置形象。PNG 最大 4 MiB，宽高各不超过 2048 像素。

普通 PNG 静态显示。**1152 × 1248** 专用于六列六行的动作图集。每格 192 × 208 像素，从左到右逐行排入待机 6 帧、招呼 4 帧、思考 6 帧、工作 6 帧、小憩 6 帧、出错 8 帧。

## 隐私与卸载

本地通信使用 Windows 当前用户 DPAPI 保护的文件，不新增监听端口。同一 Windows 用户下的软件属于信任边界。请勿分享插件数据目录、备份或真实会话标识。附件和对话可能由宿主或服务商留存。

等本轮处理结束后再退出，内存中的草稿会被丢弃。卸载前请先在桌宠解除绑定并确认成功。解绑不会删除宿主历史，也不会撤回已提交的消息。

## 验证范围

v0.4.10 把 Windows 客户端与许可放在插件的 views/start 目录，新增本地下载与校验入口，聊天和配对逻辑沿用 v0.4.9。

**v0.4.9 的 OneBot 实机验证**覆盖本人好友私聊配对、QQ 与桌宠共用同一 AstrBot 会话、开启同步后电脑 QQ 收到一条对应回复。手机端显示和平台限流尚未单独验证。隔离测试另覆盖关闭同步、回执不明时停发、独立聊天及官方 QQ 文字回归。

v0.4.8 的隔离验收覆盖标准数据目录、独立聊天、配对、重载和解绑，使用原版 AstrBot 与模拟的 QQ 和模型。上方六种动作来自 v0.4.7 的隔离桌面实机预览，图集和动作逻辑沿用原版。此前版本已实测独立会话、共享私聊上下文和 QQ 文字回复。相同的图片发送代码使用一张固定测试图完成过真实上传及单独的消息受理。**手机端图片显示待确认，模型生成图及真实语音尚未验收。**

## 许可

技术标识保留为 `GovernorDesk/astrbot_plugin_pairedlocal`。[插件代码](LICENSE)采用 AGPL-3.0-or-later，Windows 客户端代码采用 MIT。Copyright © 2026 BAsComahh。AstrBot 和 [Python 依赖](requirements.txt)各自适用原许可。

图标、预览和 36 帧角色素材单独授权，仅供本产品及配套分发使用。详见[项目素材声明](ARTWORK.md)和[客户端许可](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/download/v0.4.10/CLIENT-LICENSE.txt)。[原 v0.4.6 Beta](https://github.com/BAsComahh/astrbot_plugin_pairedlocal/releases/tag/v0.4.6-beta.1) 仍可下载。
