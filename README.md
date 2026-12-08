# ComfyUI 本地批量抽卡

一个**纯本地、离线可用**的 ComfyUI 批量抽卡工具：选择工作流 → 只读扫描种子位置 → 选择种子范围与保存目录 → 立即或延迟执行 → 严格串行出图 → 归档并汇总。

- 不调用云端 API，不消耗云端出图 token
- 不修改原工作流文件
- 不需要安装第三方 Python 包
- 默认只监听 `127.0.0.1`，不暴露到局域网

[English README](README.en.md) · [示例工作流](examples/README.md) · [兼容性](docs/COMPATIBILITY.md) · [贡献指南](CONTRIBUTING.md)

![界面截图](docs/screenshot.png)

## 功能

- **只读扫描**：解析 UI 格式和 API 格式工作流，列出所有可修改的 seed 位置、当前值、数量，以及是否处于 bypass/mute、是否连接输出。
- **预检门禁**：离线静态检查 + 在线 `/object_info` 兼容性检查；缺节点、缺模型、参数非法时禁止提交。
- **严格串行**：单工作线程，上一个任务完成并取图后才提交下一个，避免并发抢占 GPU。
- **批量抽卡**：支持种子起止、步长、64 位大整数；只替换用户勾选的 seed 位置。
- **输出归档**：默认 `<种子号>.png`；同名时 `<种子号>（1）.png`、`（2）` 递增；保留实际图片扩展名。
- **目录选择器**：保存目录可手动输入，也可点“选择…”调用本机原生文件夹对话框，避免复制路径出错。
- **立即/延迟执行**：支持相对时间（分钟/小时）和绝对时间。
- **持久化与恢复**：任务写入 SQLite，重启后保留排期；崩溃中断的 running 任务会标记失败；错过任务按宽限期处理。
- **Web 页面 + CLI**：页面用于日常操作，CLI 便于脚本化和排查。
- **分段计时**：总耗时、排队等待、预检耗时、平均每张，以及每张的生成/取图/总计耗时。

## 环境要求

| 项目 | 要求 |
|---|---|
| Python | 3.10+（仅标准库，无需 `pip install`） |
| ComfyUI | 已安装并能启动，默认地址 `http://127.0.0.1:8188` |
| 模型/节点 | 工作流所需的模型、LoRA、自定义节点已就绪 |
| 浏览器 | Chrome / Edge 等现代浏览器 |
| 操作系统 | Windows 优先验证；代码保持跨平台 |

工具本身**不包含** ComfyUI、模型文件或自定义节点。

## 快速开始

### 1. 启动 ComfyUI

按你平时的方式启动 ComfyUI，确认浏览器能打开 `http://127.0.0.1:8188`。

### 2. 启动本工具

**Windows 一键启动：** 双击项目根目录的 `start.bat`。脚本会自动检查 Python 3.10+、ComfyUI 8188、8765 端口和目录写权限，然后启动服务并打开浏览器。也可以传入输出目录：

```bat
start.bat "D:\ComfyUI\output\batch"
```

Linux / macOS：

```bash
./start.sh
```

手动启动方式：

```bash
cd D:\GitHub\comfyUI-py

python -m comfy_batch web ^
  --host 127.0.0.1 ^
  --port 8765 ^
  --out "D:\ComfyUI\output\batch" ^
  --db "D:\GitHub\comfyUI-py\data\jobs.sqlite3"
```

然后打开 `http://127.0.0.1:8765/`。

> 上面的 `^` 是 Windows 命令提示符的换行符；PowerShell 用反引号，Git Bash 用 `\`，也可以直接写成一行。

页面操作顺序：

1. 填写工作流 JSON 的完整路径，或上传 JSON；
2. 点击“扫描工作流”，查看阻断/警告与 seed 列表；
3. 勾选要修改的 seed 位置；
4. 填写种子起止、步长、保存目录；保存目录可点“选择…”直接调用本机文件夹选择器；
5. 选择立即执行或延迟执行；
6. 点击“开始抽卡”，在“任务记录”中查看进度和结果。

### 3. 可选：安装为命令

```bash
python -m pip install -e .
comfy-batch web --host 127.0.0.1 --port 8765
```

不安装也可以直接使用 `python -m comfy_batch`。`pip install -e .` 需要本机已有 `setuptools`；纯离线环境建议跳过安装，直接用模块方式运行。

## CLI 用法

### 扫描工作流

```bash
python -m comfy_batch scan --workflow ".\examples\simple_txt2img_api.json"
```

只做离线静态扫描：

```bash
python -m comfy_batch scan --workflow ".\examples\simple_txt2img_api.json" --offline
```

输出为 JSON，包含 `seed_locations`、`seed_count`、`blockers`、`warnings`、`sha256`。

### 立即执行

```bash
python -m comfy_batch run ^
  --workflow ".\examples\simple_txt2img_api.json" ^
  --seed-start 12345 ^
  --seed-end 12347 ^
  --out "D:\ComfyUI\output\batch"
```

默认选择第一个“启用且连接输出”的 KSampler seed。也可以显式指定：

```bash
--seed-node 5:seed
```

如果所选节点处于 bypass/mute，需要额外加 `--allow-inactive`（不推荐，修改不会影响输出）。

### 延迟执行

Web 页面支持相对时间和绝对时间。CLI 的 `run` 目前只做立即执行；延迟任务请在页面创建。

## 输出命名

- 首次：`<种子号>.png`
- 同名已存在：`<种子号>（1）.png`、`<种子号>（2）.png` ……
- 扩展名来自 ComfyUI 实际输出文件（通常为 `.png`）
- 不修改工作流中 `SaveImage` 的 `filename_prefix`

## 调度与恢复策略

任务保存在 SQLite（默认 `data/jobs.sqlite3`），状态包括：

`已排期` / `排队中` / `运行中` / `已完成` / `有失败或中止` / `已错过`

启动时的恢复规则：

- 上次退出时仍在 `running` 的任务：标记为失败，并提示“工具在任务执行期间退出，请检查输出目录后重跑”。
- 已到期且超过时间不超过宽限期（默认 5 分钟）：自动补跑。
- 已到期且超过宽限期：标记为“已错过”，不会突然启动长批次。
- 未来排期任务：原样保留，到点继续执行。

调整宽限期：

```bash
--grace-minutes 10
```

任务要求本工具后端进程保持运行；关闭浏览器页面不影响后台调度。

## 工作流支持与限制

支持：

- ComfyUI 画布保存的 UI 格式 JSON；
- “Save (API Format)”导出的 API 格式 JSON；
- `KSampler.seed`、`RandomNoise.noise_seed` 及名称包含 `seed` / `*_seed` 的常见输入；
- 节点的 `bypass`（mode 4）与 `mute`（mode 2）；
- 常见 LoRA 链、单采样器、二采、放大链。

已知限制：

- 子图、动态 widget、部分自定义节点的特殊序列化尚未完整展开；这类工作流建议先导出 API 格式再使用。
- UI 格式优先读取 `widgets_values_named`；缺失时按节点定义推断，复杂自定义节点可能识别不全。
- 预检能拦截大多数致命配置问题，但不能保证服务端运行时一定成功；运行时失败会记录到任务结果。
- 目前没有取消运行中任务、删除任务、重新排期的按钮。

## 项目结构

```
comfyUI-py/
├─ comfy_batch/
│  ├─ __main__.py      CLI：scan / run / web
│  ├─ workflow.py      只读扫描、UI→API 转换、预检
│  ├─ planner.py       种子范围与仅目标替换
│  ├─ executor.py      ComfyUI HTTP 客户端、严格串行执行
│  ├─ output.py        下载与命名
│  ├─ paths.py         输入路径清洗与规范化
│  ├─ folder_picker.py 本机原生文件夹选择器
│  ├─ jobs.py          任务管理与调度循环
│  ├─ store.py         SQLite 持久化、恢复、原子领取
│  ├─ models.py        任务数据模型
│  ├─ web.py           本地 HTTP 服务与 JSON API
│  └─ static/          页面、样式、脚本（无 CDN）
├─ examples/           示例工作流与说明
├─ docs/               兼容性等文档
├─ scripts/            启动前检查
├─ tests/              单元/集成测试
├─ start.bat           Windows 一键启动
├─ start.sh            Linux/macOS 启动
├─ pyproject.toml
└─ LICENSE
```

数据目录（运行时生成，已在 `.gitignore` 中忽略）：

- `output/`：默认输出目录
- `uploads/`：页面上传的工作流副本
- `data/jobs.sqlite3`：任务数据库

## 测试

```bash
python -m unittest discover -s tests -v
```

测试覆盖：工作流扫描与 bypass 转换、种子范围、只替换目标 seed、重复命名、严格串行、执行错误隔离、Web API 扫描/上传/运行/预览、延迟执行、重启持久化、错过任务恢复、大整数种子。

## 兼容性

详见 [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)。

已验证环境：

- Windows 11
- Python 3.13.12
- ComfyUI 0.47.3
- Intel Arc 140T 16GB（XPU）
- Chrome / Edge

## 安全说明

- 默认只监听 `127.0.0.1`，没有登录鉴权，**不要**直接绑定 `0.0.0.0` 暴露到公网。
- 工具会执行你选择的工作流；只加载可信来源的 JSON。
- 页面预览接口只允许访问当前任务产生并登记过的文件。

## 许可证

[MIT](LICENSE)
