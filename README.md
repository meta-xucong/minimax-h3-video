# MiniMax H3 Video — DSH Skill

通过本地 ComfyUI 生成 MiniMax H3 视频的 DeepSeek Harness 技能。支持纯文本提示词和四种图片输入模式（首帧 / 尾帧 / 关键帧 / 场景参考图），由本地 Qwen 模型负责创意设计与 prompt 编写，ComfyUI 负责视频生成，GPU 控制台负责显存互斥切换。

## 架构概览

```
┌─────────────────────────────────────────────────────────┐
│  DSH 会话（Qwen 设计 → 用户确认 → ComfyUI 生成）        │
├─────────────────────────────────────────────────────────┤
│  Ollama qwen4-uncensored  ←→  GPU 控制台 (8199)        │
│  AISelf 云端 Provider     ←→  ComfyUI H3 (8188)        │
│                                                         │
│  Qwen 占 ~26.8GB 显存，H3 峰值 ~30.5GB，互斥切换        │
└─────────────────────────────────────────────────────────┘
```

**核心流程**：Qwen 设计 prompt → 用户定稿 → 手动切到 ComfyUI → runner 提交生成 → 手动切回 Qwen。

## 文件结构

```
minimax-h3-video/
├── SKILL.md                          # 技能主文件（agent 指令）
├── assets/
│   └── H3_with_lora_workflow.json    # ComfyUI 工作流（UI 格式，含 LoRA）
├── references/
│   └── troubleshooting.md            # 环境拓扑、模型链路、故障排查
└── scripts/
    ├── h3_run.py                     # 提交+轮询客户端（核心引擎）
    ├── qwen_pipeline.py              # 定稿任务 runner（延迟执行器）
    ├── gpu_switch_console.py         # GPU 切换控制台（8199 端口）
    ├── gpu_console_launch.bat        # 控制台启动脚本
    └── qwen_design.json              # 旧版设计样例（非当前任务输入）
```

## 安装

### 前置条件

| 组件 | 要求 |
|---|---|
| DeepSeek Harness | 任意版本，Web GUI 或桌面端 |
| ComfyUI | ≥ v0.44.2，含 `nodes_minimax_h3.py`（comfy_extras 内置） |
| Ollama | 含 `qwen4-uncensored` 模型（设计阶段用） |
| GPU | NVIDIA ≥ 32GB 显存（RTX 5090 实测） |
| Python | 3.12+（脚本无第三方依赖，仅标准库） |
| GitHub CLI | `gh`（可选，用于仓库管理） |

### H3 模型文件

全部放在 `ComfyUI-Shared/models/` 下：

| 组件 | 文件 | 大小 |
|---|---|---|
| UNET | `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | 19.5 GB |
| 文本编码器 | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 14.6 GB |
| 视频 VAE | `minimax_h3_video_vae_int8_convrot.safetensors` | 2.6 GB |
| 音频 VAE | `minimax_h3_audio_vae_fp32.safetensors` | 576 MB |
| LoRA（可选） | `HMNSFW-Extreme-Realism.safetensors` | 593 MB |

### 技能安装

1. 克隆本仓库（或下载 ZIP）：

```bash
git clone https://github.com/meta-xucong/minimax-h3-video.git
```

2. 将 `minimax-h3-video/` 目录复制到 DSH 技能目录：

```
# 全局技能
%USERPROFILE%\.dsh\skills\minimax-h3-video\

# 或项目级技能
<项目目录>\.dsh\skills\minimax-h3-video\
```

3. 重启 DSH 会话或新建会话，技能自动加载。

### 计划任务（可选）

生产环境建议用 Windows 计划任务托管服务，避免 DSH 回合结束时 Job Object 回收子进程：

```powershell
# ComfyUI（无触发器，仅手动启动）
schtasks /Create /TN "ComfyUI_H3" /TR "D:\Comfy-Desktop\ComfyUI-Installs\ComfyUI (1)\ComfyUI\main.py --port 8188" /SC ONCE /ST 00:00 /RL HIGHEST /F

# GPU 控制台（登录触发）
schtasks /Create /TN "GPU_Console" /TR "C:\...\pythonw.exe C:\...\gpu_switch_console.py" /SC ONLOGON /RL HIGHEST /F
```

手动启动/停止：

```powershell
schtasks /Run /TN "ComfyUI_H3"     # 启动 ComfyUI
schtasks /End /TN "ComfyUI_H3"     # 停止
schtasks /Run /TN "GPU_Console"    # 启动控制台
```

### 路径配置

`h3_run.py` 顶部的 `OUTPUT_DIR` 需指向你的 ComfyUI output 目录：

```python
OUTPUT_DIR = r'D:/Comfy-Desktop/ComfyUI-Installs/ComfyUI (1)/ComfyUI/output'
```

## 使用方法

### 在 DSH 会话中

技能加载后，对 agent 说：

> "我想生成一个 H3 视频：一个女人在雨中的东京街头走过，霓虹灯反射在积水里"

Agent 会按 SKILL.md 的六阶段流程引导你：

1. **加载 Qwen** — 确认 DSH 使用本地 Qwen 模型，Ollama 可用
2. **讨论设计** — 多轮讨论 prompt、参数、图片输入，定稿后写入 JSON
3. **打开控制台** — 启动 GPU 控制台，暂停等你切换
4. **手动切换** — 你在 8199 控制台切到 ComfyUI，DSH 切到 AISelf 模型，输入"继续"
5. **执行生成** — runner 校验状态后提交 ComfyUI，轮询等待完成
6. **切回 Qwen** — 手动切回，准备下一个任务

### 图片输入

支持两种传入方式：

**方式一：会话窗口传图**

直接在 DSH 聊天窗口粘贴或拖入图片，用自然语言说明用途：

> "这张是首帧，这张是尾帧"
> "这两张是场景参考图，第一张是街道，第二张是角色"

Agent 自动识别类型并映射到对应字段。

**方式二：本地路径**

> "首帧图在 D:\images\first.png，尾帧图在 D:\images\last.png"

### 四种图片模式

| 模式 | 说明 | 提示词写法 |
|---|---|---|
| 首帧图 | 视频第 0 帧 | 描述图片之后的动作与运镜 |
| 尾帧图 | 视频最后一帧 | 描述从开场到该画面的过程 |
| 关键帧图 | 任意帧锚定（可多个） | 提到该帧对应的画面内容 |
| 场景参考图 | ≤9 张参考（与首尾帧/关键帧互斥） | 用 `<Picture 1>`、`<Picture 2>` 标签指代 |

组合规则：首帧+尾帧可组合，首尾帧+多个关键帧可组合，参考图与它们互斥。

### 定稿 JSON 格式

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
  "first_frame": "C:\\abs\\path\\first.png",
  "last_frame": "C:\\abs\\path\\last.png",
  "keyframes": [{"path": "C:\\abs\\path\\mid.png", "frame_idx": 24}],
  "refs": ["C:\\abs\\path\\scene1.png", "C:\\abs\\path\\scene2.png"]
}
```

所有图片字段可选，均为绝对路径，支持 png/jpg/jpeg/webp。

### 手动调用 runner

```bash
python scripts/qwen_pipeline.py --design-file "C:\path\to\design.json"
```

Runner 会：
1. 校验 JSON 字段和图片路径
2. 检查 Ollama 已停止、ComfyUI 已就绪
3. 调用 `h3_run.py --require-ready --watch` 提交生成
4. 轮询等待完成，输出视频路径

### h3_run.py 独立调用

```bash
# 纯文本
python scripts/h3_run.py --prompt "a woman walking in rain" --watch

# 首帧+尾帧
python scripts/h3_run.py --prompt "..." --first-frame D:\a.png --last-frame D:\b.png

# 关键帧
python scripts/h3_run.py --prompt "..." --keyframe D:\c.png:24 --keyframe D:\d.png:48

# 场景参考图
python scripts/h3_run.py --prompt "... <Picture 1> ... <Picture 2> ..." --ref D:\s1.png --ref D:\s2.png
```

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 生成成功 |
| 1 | 提交失败或图片参数错误 |
| 2 | 服务未就绪（`--require-ready` 下） |
| 3 | 服务崩溃（连接丢失 > 5 分钟） |
| 4 | 超时（默认 7200 秒） |
| 10 | runner 预检失败（Ollama 未停或 ComfyUI 未就绪） |

## 参数说明

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--prompt` | 工作流默认 | 英文提示词 |
| `--seed` | 随机 | 随机种子 |
| `--steps` | 18 | 采样步数 |
| `--length` | 56 | 帧数（24fps，56 帧 ≈ 2.3 秒） |
| `--width` / `--height` | 768 / 432 | 输出分辨率 |
| `--lora-strength` | 1.0 | LoRA 强度（0-2） |
| `--prefix` | H3_run | 输出文件名前缀 |
| `--timeout` | 7200 | 超时秒数 |
| `--watch` | — | 显示采样进度 |
| `--require-ready` | — | ComfyUI 未就绪时退出不自动启动 |

## 时长换算

H3 固定 24fps。`length` 帧数会被向上取整到 17k+5 网格（5, 22, 39, 56, 73, 90, 107, 124, ...）。

| 秒数 | 帧数 | 说明 |
|---|---|---|
| 2.3s | 56 | 默认 |
| 5s | 124 | 常用 |
| 10s | 240 | 长视频 |

实测参考（RTX 5090）：768×432 / 56 帧约 16-22 秒；1920×1072 / 240 帧约 47 分钟。

## 故障排查

详见 [references/troubleshooting.md](references/troubleshooting.md)。速查：

| 症状 | 处理 |
|---|---|
| 8199 拒绝连接 | `schtasks /Run /TN "GPU_Console"` |
| 8188 不通 | `schtasks /Run /TN "ComfyUI_H3"`，等 30-60 秒 |
| HTTP 400 提交失败 | 检查工作流节点连接，看 `h3_run.py` stdout |
| 图片上传失败 | 检查路径存在性、扩展名、ComfyUI input 目录权限 |
| 控制台显示"已停止"但实际在跑 | 生成期间 GPU 满载导致探测超时，看端口 8188 是否在监听 |
| 进程无日志死亡 | Blackwell + ComfyUI 0.44.2 已知问题，重启计划任务 |
| LoRA 未生效 | 看日志 `N patches attached`：210 = 生效，0 = 未加载 |

## 技术细节

### 工作流转换

`h3_run.py` 内置 `ui_to_api()` 将 ComfyUI UI 格式工作流转换为 API prompt 格式：
- 连接型输入填 `[node_id, slot]` 引用
- Widget 值按 schema 顺序消费 `widgets_values`
- 节点类型从 `/object_info` 动态获取

### 图片注入

`apply_images()` 在提交前修改 API prompt：

- **首帧/尾帧**：上传到 ComfyUI input 目录，创建 `LoadImage` 节点，连线到 H3 节点的 `first_frame`/`last_frame`
- **关键帧**：链式创建 `MiniMaxH3AddGuide` 节点，每个锚定一帧，最终 `positive` 输出接入 `BasicGuider.conditioning`
- **参考图**：整体替换 H3 节点为 `MiniMaxH3ReferenceToVideo`，autogrow 槽位 `ref_images.ref_image_0..8`，下游连线重定向

### GPU 控制台

`gpu_switch_console.py` 提供：
- 后台线程每 3 秒探测 Ollama / ComfyUI / nvidia-smi
- `/api/status` 毫秒级返回缓存结果
- 手动切换按钮（Qwen ↔ ComfyUI）
- 显存占用、模型加载状态显示

## License

MIT