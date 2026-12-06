---
name: minimax-h3-video
description: 通过本地 ComfyUI 生成 MiniMax H3 视频。用户要求构思、讨论、定稿或生成 H3 视频时使用。本技能必须严格按本文件的 Qwen 设计、人工模式切换、继续执行、人工切回 Qwen 顺序工作。
agent_created: true
---

# MiniMax H3 Video Workflow

本机链路为 DSH + Ollama `qwen-local/qwen4-uncensored`、AISelf 云端 Provider、GPU 控制台 `http://127.0.0.1:8199/` 和 ComfyUI H3 `http://127.0.0.1:8188/`。Qwen 与 ComfyUI 共用 GPU 显存。阶段切换由用户在控制台手动完成，DSH 会话模型也由用户手动选择。

## Mandatory Sequence

每个视频任务必须依次完成以下阶段，不得跳过、合并或自动代替用户切换。`qwen_pipeline.py` 只能在用户输入“继续”后运行。

### 1. Load Qwen4 for design

- 确认当前 DSH 会话使用 Provider `qwen-local`、Model `qwen4-uncensored`。如果当前模型不是它，先停在这里，请用户在 DSH 模型选择器切回本地 Qwen。
- 确认 Ollama API 可用。若不可用，启动 `scripts/gpu_console_launch.bat`，请用户在控制台手动切到 Qwen，并等状态显示服务就绪后再继续。
- 若 Ollama 可用但 `qwen_loaded=false`，当前 DSH 本地 Qwen 的首轮请求可负责加载模型。收到 Qwen 回复后再检查 `http://127.0.0.1:8199/api/status`。只有 `mode=qwen` 且 `qwen_loaded=true` 才进入设计讨论；否则暂停并说明状态。
- 不调用 `qwen_pipeline.py` 生成设计。设计对话必须由当前 DSH 会话中的 Qwen 完成。

### 2. Discuss and finalize the design

- 与用户多轮讨论视频任务指令，按用户反馈修改镜头、动作、构图、风格、时长和参数。不要把一次性生成的草案当作定稿。
- 展示完整最终 prompt、ComfyUI 参数和将要使用的文件路径，等待用户明确确认定稿。
- 确认后，在当前 DSH 工作区创建唯一任务文件 `minimax-h3-pending-<task-id>.json`，格式如下：

```json
{
  "prompt": "Final English MiniMax H3 prompt",
  "seed": 123,
  "steps": 18,
  "length": 56,
  "width": 768,
  "height": 432,
  "lora_strength": 1.0,
  "prefix": "H3_run",
  "model": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
  "first_frame": "C:\\abs\\path\\first.png",
  "last_frame": "C:\\abs\\path\\last.png",
  "keyframes": [{"path": "C:\\abs\\path\\mid.png", "frame_idx": 24}],
  "refs": ["C:\\abs\\path\\scene1.png", "C:\\abs\\path\\scene2.png"]
}
```

四个图片字段全部可选，均为绝对路径，支持 png/jpg/jpeg/webp。`refs` 与 `first_frame`/`last_frame`/`keyframes` **可自由组合**（参考图进 `MiniMaxH3ReferenceToVideo` 槽位，锚点类仍走 keyframe 通道），参考图槽位总数 = refs + 锚点类图片数，上限 9。`model` 仅在用到 `refs` 时必填（ref2va 扩散模型文件名，见 Image Inputs 的模型说明）。无图片时省略即可。

- 同时创建同任务名的 `.cmd` 启动文件。它只调用本 Skill 的 `scripts/qwen_pipeline.py --design-file "<JSON 的绝对路径>"`，不可在 `.cmd` 中加入服务切换、停止进程或生成以外命令。用工作区中可用的 Python 命令调用固定 runner，不要嵌入或执行模型生成的任意 Python 代码。
- 确认 JSON 可解析、字段与定稿一致、启动文件里的 JSON 路径准确。回复用户文件路径，并明确当前仍在设计阶段，尚未提交 ComfyUI 任务。

### 3. Open the switch console and pause

- 在设计定稿且文件检查通过后启动 `scripts/gpu_console_launch.bat`。它会在控制台未运行时通过计划任务 `GPU_Console` 拉起服务（任务缺失时退回直接 `start python.exe`），并用外部浏览器打开 `http://127.0.0.1:8199/`。
- 控制台进程必须由 `GPU_Console` 计划任务（pythonw、脱离 DSH Job Object）或用户手动运行承载。DSH 回合内用 `Start-Process`/`start` 直接拉起的子进程会在回合结束时被 Job Object 连带回收，表现为页面"重新连接中"或 8199 拒绝连接——此时执行 `schtasks /Run /TN "GPU_Console"` 恢复，不要在 DSH 里重新 Start-Process。
- 告知用户下一步需要先在控制台手动切换到 ComfyUI，再在 DSH 模型选择器手动切换到 AISelf 云端模型。
- 此时停止工作并等待用户输入“继续”。不得启动 runner、`h3_run.py`、`qwen_pipeline.py` 的其他路径或 ComfyUI 计划任务。

### 4. Wait for the user to switch modes

- 收到“继续”前，不执行生成。
- 收到“继续”后，先确认当前 DSH 模型选择为 AISelf Provider，再读取控制台 `/api/status`。必须同时满足 `comfyui=true`、`qwen_loaded=false`、`ollama=false`。
- 服务状态一律用端口/HTTP 判定（`netstat -ano`、Ollama `/api/version`、控制台 `/api/status`），不要用 `tasklist`/`Get-Process`——DSH 沙箱只列出本回合进程树，Ollama、控制台等外部进程会"消失"，`tasklist` 查不到不代表没运行。
- 任一条件不满足时，停止并告知用户控制台状态与需要完成的手动切换。不要自行切换、杀进程或重启服务。

### 5. Run the finalized task

- 状态检查通过后，只运行该任务对应的 `.cmd` 文件。runner 会再次校验 Ollama 进程/API 已停止且 ComfyUI 已就绪，校验失败就退出，不会自动切换服务。
- runner 只读取 JSON 中已确认的 prompt 和参数，再以 `--require-ready` 调用 `scripts/h3_run.py`。即使 ComfyUI 在预检后掉线，底层脚本也只会退出，不会自行启动服务。不要重新设计 prompt、替换文件或自动重试生成。
- 生成成功后提供输出视频的本地路径和 `http://127.0.0.1:8188/view?...` 预览地址。失败时报告错误并保留当前模式，等待用户决定如何处理。

### 6. Return to Qwen for the next task

- 视频完成后告知用户在 8199 控制台手动切回 Qwen，并在 DSH 模型选择器手动切回 `qwen-local/qwen4-uncensored`。
- 下一轮设计须等用户确认 Qwen 已加载并成为当前 DSH 模型后再开始。不要在本步骤自动操作控制台或改动 DSH 模型选择。

## Image Inputs

用户在会话窗口传图或给出本地路径时，按以下规则处理。图片共四种用途，可任意组合：首帧+尾帧、首尾帧+多个关键帧、**参考图+首尾帧/关键帧（形象卡+首帧混用）**。参考图与锚点类图片走两条独立通道，互不冲突。

### 落盘

- 用户直接给出本地路径：校验文件存在且扩展名为 png/jpg/jpeg/webp，直接使用该绝对路径。
- 用户在会话窗口传图：图片随消息到达时，DSH 附件子系统已将其持久化存储，消息描述符携带文件名、摘要和只读存储路径。优先使用描述符中的存储路径；描述符无路径或路径不可读时，复制到工作区 `h3-inputs/<task-id>/` 目录（保留原文件名，重名加序号），使用复制后的绝对路径。落盘后向用户回显每张图的路径。
- 定稿 JSON 中只写绝对路径，不写相对路径。

### 自然语言类型识别

用户用自然语言说明图片用途时，按以下映射识别类型：

- 首帧 / 开头图 / 第一帧 → `first_frame`
- 尾帧 / 结尾图 / 最后一帧 → `last_frame`
- 关键帧 / 中间帧 / 场景切换图 → `keyframes`（帧号向用户确认，或按用户给的时间点 × 24 推算）
- 参考图 / 场景图 / 角色图 / 风格图 → `refs`

多图时按用户描述的顺序对应（"第一张是首帧，第二张是尾帧"）。用户未说明类型时，逐张询问或根据图片内容推断后向用户确认，不要静默假定。定稿前向用户回显每张图的类型、帧号（如有关键帧）和最终路径。

### 四种模式与提示词写法

| 模式 | JSON 字段 | h3_run.py 参数 | 提示词写法 |
|---|---|---|---|
| 首帧图 | `first_frame` | `--first-frame` | 图片即视频第 0 帧，prompt 描述图片之后的动作与运镜，不要重复描述静态外观 |
| 尾帧图 | `last_frame` | `--last-frame` | 图片锚定在最后一帧，prompt 描述从开场到该画面的过程 |
| 关键帧图 | `keyframes` | `--keyframe PATH:IDX`（可重复） | 图片锚定在 `frame_idx` 帧（0 起，负数从尾数起），prompt 需提到该帧对应的画面内容 |
| 场景参考图 | `refs` | `--ref`（可重复，≤9 张） | prompt 中必须用 `<Picture 1>`、`<Picture 2>` 标签按顺序指代参考图，如 "a woman like <Picture 1> walks through the street of <Picture 2>" |

- 首帧+尾帧同时给时，两者都走 `MiniMaxH3ImageToVideo` 的输入，prompt 描述首尾之间的过渡。
- 关键帧帧号建议：0 = 首帧、`length - 1` = 尾帧、中间值 = 场景切换点。帧号必须小于 `length`。
- 参考图模式下 H3 节点被 `MiniMaxH3ReferenceToVideo` 替换，`<Picture i>` 的编号按 `refs` 数组顺序 1 起。参考图只缩不放大，短边超过 2048 会被缩小。
- **混用（refs + 锚点类）**：参考图进 ref 槽位（身份/风格/场景，文本编码器可见），首帧/尾帧/关键帧仍走 keyframe 通道（时间轴硬锚点）。典型用法：形象卡放 `refs[0]`（`<Picture 1>` = 人物身份锁），首帧图放 `first_frame`（第 0 帧硬锚点）。参考图槽位总数 = refs + 锚点类图片数，上限 9。
- 设计阶段向用户回显每张图的类型、帧号（如有关键帧）和最终 prompt，等用户确认后写入定稿 JSON。

### 参考图模式的模型要求（ref2va）

`refs` 走 `MiniMaxH3ReferenceToVideo`，官方模板搭配 **ref2va** 扩散模型；本机 `D:/Comfy-Desktop/ComfyUI-Shared/models/diffusion_models/` 目前只有 `minimax_h3_fl2va_pruned_int8_convrot.safetensors`（fl2va，首尾帧模式用）。用到 `refs` 时：

- 设计 JSON 必须写 `model` 字段（ref2va 文件名），`qwen_pipeline.py` 据此校验并透传 `--model`。
- 若本机没有该文件，先下载 `minimax_h3_ref2va_pruned_int8_convrot.safetensors`（约 19.5GB，HF `Comfy-Org/MiniMax-H3` 的 `diffusion_models/`）到共享模型目录，或向用户说明后改用纯锚点模式。
- 仅首尾帧/关键帧（无 refs）时不需要 `model`，走默认 fl2va 工作流。

## Runner Contract

`scripts/qwen_pipeline.py` 是定稿任务的延迟执行器，不是设计或切换工具。唯一支持的执行入口为：

```text
python "<Skill 目录>/scripts/qwen_pipeline.py" --design-file "<已确认 JSON 的绝对路径>"
```

它要求 `prompt` 为非空字符串；可选参数为 `seed`、`steps`、`length`、`width`、`height`、`lora_strength`、`prefix`、`model`（H3 扩散模型文件名，用到 `refs` 时必填），以及图片字段 `first_frame`、`last_frame`、`keyframes`（`[{path, frame_idx}]`）和 `refs`（路径数组，≤9，可与首尾帧/关键帧混用；refs + 锚点类图片总数 ≤9）。图片路径在提交前校验存在性，缺失即报错退出。未确认的设计文件、错误 JSON、Ollama/Qwen 仍运行或 ComfyUI 未就绪时，不会提交生成。

`scripts/qwen_design.json` 是旧版设计流程留下的样例文件，不是当前任务定稿，也不得作为 runner 的默认输入。每个新任务都使用单独的用户确认 JSON 文件。

不要直接调用 `scripts/h3_run.py`，因为默认入口会在 ComfyUI 未运行时自动启动服务，这会绕开人工切换关卡。只有 runner 在全部状态检查通过后才能调用带 `--require-ready` 的入口。不要使用旧式 `--brief`、`--design-only` 或任何自动停止 Ollama、启动 ComfyUI 的流程。

## Hardware and Recovery Notes

- GPU 控制台地址为 `http://127.0.0.1:8199/`，ComfyUI 地址为 `http://127.0.0.1:8188/`。
- GPU 控制台的 Qwen 与 ComfyUI 切换按钮由用户点击。Qwen 模型未出现在 Ollama `/api/ps` 时，控制台不得显示 Qwen 已驻留。
- ComfyUI 由计划任务 `ComfyUI_H3` 托管。仅在用户明确选择控制台的 ComfyUI 切换后由控制台启动。
- GPU 控制台由计划任务 `GPU_Console` 托管（登录触发、失败自动重启 3 次、`IgnoreNew` 多实例策略），以 `pythonw.exe` 运行 `scripts/gpu_switch_console.py`，无窗口、脱离 DSH Job Object。`gpu_switch_console.py` 内所有 `subprocess` 调用必须带 `creationflags=CREATE_NO_WINDOW (0x08000000)`，否则每次 nvidia-smi/netstat 轮询会闪出终端窗口。
- H3 默认工作流资产为 `assets/H3_with_lora_workflow.json`。默认参数为 768x432、56 帧、Euler、18 steps、LoRA strength 1.0。
- 生成文件保存在 `D:/Comfy-Desktop/ComfyUI-Installs/ComfyUI (1)/ComfyUI/output/`。
- HTTP 400 通常表示工作流字段或节点连接不匹配。服务崩溃时检查 `comfyui_task.log`。向用户报告状态后等待其决定，不自动切换或重试。
- 时长换算：H3 工作流固定 24fps，`length` 帧数 = 秒数 × 24（10 秒 = 240 帧）。1080p/240 帧实测总耗时约 47 分钟（2026-12-06，模型初始化约 2.5 分钟，每步约 154 秒），输出分辨率为 1920×1072（编码对齐）。`h3_run.py` 默认 `--timeout 7200` 秒；超时后不会立即失败，而是继续检查 history 与输出目录，确认无新视频才报超时（exit 4）。
- 轮询容错：生成期间 GPU 满载，ComfyUI 的 HTTP 接口可能超时。`h3_run.py` 对单次或短暂的轮询失败只打印警告并继续，连续失败且持续 5 分钟以上才判定服务崩溃（exit 3）。exit 3 时先用 8188 端口和 `/system_stats` 确认，不要在服务仍在运行时执行 `schtasks /Run /TN "ComfyUI_H3"`，否则会打断正在进行的任务。
- 控制台状态：`gpu_switch_console.py` 由后台线程每 3 秒探测一次，`/api/status` 只返回缓存结果（毫秒级返回）。超过 15 秒未更新时返回 `stale=true`，页面提示"探测暂时无响应"。ComfyUI 的 HTTP 探测超时但 8188 端口仍在监听时判定为运行中，避免生成期间误报"已停止"。
- `gpu_console_launch.bat` 必须保持 ASCII-only：系统 ANSI 代码页为 936（GBK），cmd.exe 按 CP936 解析 UTF-8 无 BOM 的中文注释/echo 会把片段当命令执行。探测超时用 `--max-time 5`（控制台 `/api/status` 现由后台缓存返回，毫秒级，见 troubleshooting），等待用 `ping -n 2 127.0.0.1 >nul`（`timeout /t` 在 stdin 重定向下报 "Input redirection is not supported"）。
