# 贡献指南

感谢你愿意改进 ComfyUI 本地批量抽卡工具。这个项目优先保证：

1. **纯本地、离线可用**；
2. **不修改用户工作流文件**；
3. **严格串行执行**，不并发抢占 GPU；
4. **只依赖 Python 标准库**。

## 开发环境

- Python 3.10+
- 本机可运行的 ComfyUI（做真实回归时需要）
- 不需要安装第三方 Python 包

```bash
git clone <仓库地址>
cd comfyUI-py
python -m unittest discover -s tests -v
```

## 目录约定

- `comfy_batch/workflow.py`：扫描、UI→API 转换、预检
- `comfy_batch/planner.py`：种子范围与目标替换
- `comfy_batch/executor.py`：ComfyUI 客户端与串行执行
- `comfy_batch/output.py`：命名与取图
- `comfy_batch/store.py`：SQLite 持久化与恢复
- `comfy_batch/jobs.py`：调度器
- `comfy_batch/web.py`：本地 HTTP API
- `comfy_batch/static/`：页面资源，禁止引入外部 CDN
- `tests/`：单元/集成测试

## 提交前检查

```bash
python -m unittest discover -s tests -v
node --check comfy_batch/static/app.js   # 修改前端时执行
python -m compileall -q comfy_batch tests
```

如果改动涉及真实 ComfyUI 调用，请至少手动跑一次：

```bash
python -m comfy_batch scan --workflow ".\examples\simple_txt2img_api.json"
python -m comfy_batch run --workflow ".\examples\simple_txt2img_api.json" --seed-start 12345 --seed-end 12345 --out ".\output"
```

## 新增节点/工作流支持

- 优先通过数据驱动方式支持，不要在调度器里硬编码具体工作流。
- 新增 seed 识别规则时，同时补充测试，覆盖“普通启用、bypass、mute、未连接输出”四种情况。
- UI→API 转换必须保持前端 `graphToPrompt` 语义：连线覆盖 widget、mode 4 旁路到同类型输入、mode 2 跳过。
- 不要修改用户原工作流文件；所有替换只在内存中的 prompt 副本上进行。

## 代码风格

- 标准库优先，不新增运行时依赖。
- 对外部输入（路径、JSON、时间、种子）做显式校验。
- 错误信息要能指导用户下一步操作。
- 页面不得使用 `innerHTML` 插入用户数据，统一使用 `textContent`。
- 不提交个人路径、密钥、模型文件、生成图片或本地数据库。

## 提交信息

建议使用清晰的动词开头，例如：

- `feat: support noise_seed inputs`
- `fix: keep bypass chain when converting UI workflow`
- `docs: add English README`
- `test: cover scheduled job recovery`

## 安全

- 默认只监听 `127.0.0.1`；不要提交把服务暴露到公网的默认配置。
- 预览接口必须校验文件属于当前任务，不能变成任意文件读取。
- 不接受会静默修改原工作流或绕过预检的改动。
