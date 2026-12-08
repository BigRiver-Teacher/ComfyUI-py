# 示例工作流

## simple_txt2img_api.json

一个标准 API 格式的文生图工作流，只使用 ComfyUI 核心节点：

`CheckpointLoaderSimple → CLIPTextEncode ×2 → EmptyLatentImage → KSampler → VAEDecode → SaveImage`

用途：

- 演示工具如何扫描 seed；
- 演示 `--seed-node 5:seed` 的用法；
- 作为最小可运行模板。

使用前：

1. 把 `ckpt_name` 改成你本机 `models/checkpoints/` 中实际存在的模型文件名；
2. 确认 ComfyUI 已启动；
3. 扫描：

```bash
python -m comfy_batch scan --workflow ".\examples\simple_txt2img_api.json"
```

4. 单种子试跑：

```bash
python -m comfy_batch run ^
  --workflow ".\examples\simple_txt2img_api.json" ^
  --seed-start 12345 ^
  --seed-end 12345 ^
  --out ".\output"
```

如果模型文件名不匹配，扫描会明确报“值不在可用选项中”，这是预检门禁在生效。

## 关于 UI 格式

工具同时支持 ComfyUI 画布保存的 UI 格式 JSON。UI 格式包含节点位置、连线和 `widgets_values`；工具会按前端 `graphToPrompt` 语义转换：

- mode 4（bypass）节点不进入 prompt，输出旁路到同类型上游输入；
- mode 2（mute）节点直接跳过；
- 连线输入覆盖对应 widget 值。

复杂工作流（子图、动态 widget、特殊自定义节点）建议在 ComfyUI 中先执行一次 `Save (API Format)`，再用导出的 API JSON。

## 不要提交什么

示例目录只放**脱敏、可公开**的工作流。不要提交：

- 个人路径、用户名；
- 私有提示词或角色设定；
- 模型文件、LoRA 文件；
- 生成的图片；
- API key、令牌或服务地址。
