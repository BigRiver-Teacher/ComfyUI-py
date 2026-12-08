# ComfyUI Local Batch Seed Runner

A **local-first, offline-capable** batch seed runner for ComfyUI: pick a workflow, scan its seed inputs read-only, choose a seed range and output folder, then run immediately or on a schedule with strict serial execution.

- No cloud API calls, no cloud image tokens
- Never writes back to the original workflow
- No third-party Python packages required
- Listens on `127.0.0.1` only by default

[中文 README](README.md) · [Example workflow](examples/README.md) · [Compatibility](docs/COMPATIBILITY.md) · [Contributing](CONTRIBUTING.md)

![Screenshot](docs/screenshot.png)

## Features

- **Read-only scan** of UI-format and API-format workflows: list every seed input, current value, count, bypass/mute state, and output reachability.
- **Preflight gate**: offline static checks plus live `/object_info` validation. Missing nodes, missing models, or invalid enum values block submission.
- **Strict serial execution**: a single worker; the next job is submitted only after the previous one finishes and its images are fetched.
- **Batch seeds**: inclusive start/end, step, 64-bit integers; only the selected seed inputs are replaced.
- **Output naming**: `<seed>.png` by default; duplicates become `<seed>（1）.png`, `（2）`, etc. Actual image extension is preserved.
- **Folder picker**: type the output folder or use “选择…” to open the native local folder dialog, avoiding copy/paste path errors.
- **Immediate or delayed execution**: relative delay (minutes/hours) or absolute local time.
- **Persistence and recovery**: jobs live in SQLite; scheduled jobs survive restarts; interrupted running jobs are marked failed; overdue jobs follow a grace policy.
- **Web UI and CLI**.
- **Timing breakdown**: total, queue wait, preflight, average per image, and generation/download/total time for each seed.

## Requirements

| Item | Requirement |
|---|---|
| Python | 3.10+ (standard library only) |
| ComfyUI | Running locally, default `http://127.0.0.1:8188` |
| Models/nodes | Everything referenced by your workflow must already be installed |
| Browser | Chrome / Edge or another modern browser |
| OS | Windows verified first; code kept cross-platform |

This project does **not** bundle ComfyUI, models, or custom nodes.

## Quick start

Start ComfyUI first.

**Windows one-click:** double-click `start.bat`. It checks Python 3.10+, ComfyUI on 8188, port 8765 and writable folders, then starts the service and opens the browser. Optional output folder:

```bat
start.bat "D:\ComfyUI\output\batch"
```

Linux / macOS:

```bash
./start.sh
```

Manual start:

```bat
cd D:\GitHub\comfyUI-py

python -m comfy_batch web --host 127.0.0.1 --port 8765 --out "D:\ComfyUI\output\batch" --db "D:\GitHub\comfyUI-py\data\jobs.sqlite3"
```

Open `http://127.0.0.1:8765/`.

1. Enter a workflow JSON path or upload one.
2. Click **Scan workflow** and review blockers/warnings and the seed table.
3. Select seed inputs, enter start/end/step and output folder. Use “选择…” to pick the folder natively.
4. Choose immediate or delayed execution.
5. Click **Start** and watch the job list.

Optional installation (requires `setuptools`; skip it in offline environments and use `python -m comfy_batch` directly):

```bash
python -m pip install -e .
comfy-batch web --host 127.0.0.1 --port 8765
```

## CLI

```bash
# Scan
python -m comfy_batch scan --workflow ".\examples\simple_txt2img_api.json"

# Offline static scan only
python -m comfy_batch scan --workflow ".\examples\simple_txt2img_api.json" --offline

# Immediate run
python -m comfy_batch run --workflow ".\examples\simple_txt2img_api.json" --seed-start 12345 --seed-end 12347 --out "D:\ComfyUI\output\batch"
```

The default target is the first active, output-reachable KSampler seed. Use `--seed-node 5:seed` to choose explicitly. Delayed jobs are created from the web UI.

## Scheduling and recovery

Job states: `scheduled`, `queued`, `running`, `success`, `failed`, `missed`.

On startup:

- jobs left in `running` are marked failed with an explanation;
- overdue jobs within the grace window (default 5 minutes) are requeued;
- jobs overdue beyond the window are marked `missed`;
- future scheduled jobs are kept and will run at their due time.

The backend process must stay running for scheduled jobs to fire. Closing the browser page is fine.

## Workflow support

Supported: UI-format canvas JSON, API-format JSON, `seed` / `noise_seed` / `*_seed` inputs, bypass (mode 4), mute (mode 2), common LoRA chains and two-stage sampling.

Known limits: subgraphs, dynamic widgets, and unusual custom-node serialization are not fully expanded; export API format for those. Preflight catches most fatal configuration issues but cannot guarantee runtime success.

## Project layout

```
comfy_batch/
  __main__.py    CLI
  workflow.py    scan / conversion / validation
  planner.py     seed range and target-only replacement
  executor.py    ComfyUI HTTP client and serial runner
  output.py      download and naming
  jobs.py        job manager and scheduler
  store.py       SQLite persistence and recovery
  models.py      job model
  web.py         local HTTP API
  static/        bundled UI assets (no CDN)
examples/        example workflows
docs/            compatibility notes
tests/           unit and integration tests
```

Runtime directories (ignored by Git): `output/`, `uploads/`, `data/`.

## Tests

```bash
python -m unittest discover -s tests -v
```

Coverage includes scanning and bypass conversion, seed ranges, target-only replacement, duplicate naming, strict serial execution, error isolation, web scan/upload/run/preview, delayed execution, restart persistence, missed-job recovery, and large integer seeds.

## Compatibility

See [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md). Verified on Windows 11, Python 3.13.12, ComfyUI 0.47.3, Intel Arc 140T 16GB (XPU), Chrome/Edge.

## Security

- Default bind is `127.0.0.1` and there is no authentication. Do **not** expose it on `0.0.0.0`.
- The tool runs the workflow you select; only load trusted JSON.
- Preview endpoints only serve files recorded by the current job.

## License

[MIT](LICENSE)
