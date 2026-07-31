# PSBench

PSBench evaluates computer-use agents on 600 image-editing tasks in Adobe Photoshop. The initial open-source release includes one agent: Claude Computer Use.

Each task contains a starting image, an English natural-language instruction, a development reference image, and a task-specific visual rubric. Claude interacts with the visible Photoshop interface. The final rendered image is exported to PNG and evaluated by a multimodal LLM judge.

The judge checks only visible effects in the rendered result. It does not inspect layers, masks, adjustment layers, blend modes, or editing history.

## Important Notice

Adobe Photoshop is commercial software and is not distributed with PSBench. Users must install and license Photoshop separately.

PSBench currently requires Windows because it uses Photoshop COM automation to select the configured Photoshop installation, open task images, export results, and reset documents.

## Repository Layout

```text
PSBench/
|-- agents/
|   |-- __init__.py
|   |-- agent_base.py
|   `-- llm_agents.py
|-- tasks/
|   |-- 001/
|   |   |-- 001.json
|   |   |-- 001_start.jpg
|   |   |-- 001_end.jpg
|   |   `-- 001_rubric.json
|   `-- ...
|-- photoshop_env.py
|-- photoshop_evaluators.py
|-- run_single_example.py
|-- run.py
|-- requirements.txt
`-- README.md
```

## Task Format

Each `tasks/<id>/` directory contains:

- `<id>.json`: task metadata and English instruction.
- `<id>_start.<ext>`: source image opened in Photoshop.
- `<id>_end.<ext>`: development reference used to author and validate the rubric. It is not sent to the judge during benchmark evaluation.
- `<id>_rubric.json`: task-specific visible-result criteria.

The judge receives only the instruction, rubric, START image, and candidate RESULT image. A task passes only when every rubric criterion passes. No partial numeric score is produced.

## System Requirements

- Windows 10 or Windows 11
- Adobe Photoshop installed and activated
- Python 3.10 or later
- A 1920 x 1080 primary display at 100% Windows scaling by default
- An Anthropic or Anthropic-compatible endpoint with Claude Computer Use support
- An OpenAI-compatible multimodal `/chat/completions` endpoint for evaluation

Install Python dependencies:

```powershell
pip install -r requirements.txt
```

## Environment Variables

PSBench does not read API keys from JSON configuration files. Configure all credentials through environment variables.

### Claude Computer Use

```powershell
$env:ANTHROPIC_API_KEY = "YOUR_ANTHROPIC_API_KEY"
$env:CLAUDE_MODEL = "YOUR_COMPUTER_USE_MODEL"
```

When using an Anthropic-compatible proxy:

```powershell
$env:ANTHROPIC_BASE_URL = "https://your-provider.example/anthropic"
```

When using the official Anthropic endpoint, leave `ANTHROPIC_BASE_URL` unset.

The Computer Use tool and beta identifiers can be overridden when required by a provider:

```powershell
$env:CLAUDE_COMPUTER_TOOL_TYPE = "computer_20251124"
$env:CLAUDE_COMPUTER_USE_BETA = "computer-use-2025-11-24"
```

### Multimodal Judge

```powershell
$env:PSBENCH_JUDGE_API_KEY = "YOUR_JUDGE_API_KEY"
$env:PSBENCH_JUDGE_BASE_URL = "https://your-provider.example/v1"
$env:PSBENCH_JUDGE_MODEL = "YOUR_MULTIMODAL_JUDGE_MODEL"
```

### Photoshop

Specify the exact Photoshop executable to make the tested version reproducible:

```powershell
$env:PHOTOSHOP_EXECUTABLE = "C:\Program Files\Adobe\Adobe Photoshop 2024\Photoshop.exe"
```

The default Claude coordinate mapping expects a 1920 x 1080 display. Alternative display sizes can be configured explicitly:

```powershell
$env:PSBENCH_SCREEN_WIDTH = "1920"
$env:PSBENCH_SCREEN_HEIGHT = "1080"
```

The configured dimensions must match the active Windows display exactly.

## Running PSBench

Run one task:

```powershell
python run.py --task-filter 001
```

Run several tasks:

```powershell
python run.py --task-filter 001 051 101
```

Run all 600 tasks:

```powershell
python run.py
```

Override the Photoshop executable for one run:

```powershell
python run.py `
  --task-filter 001 `
  --photoshop-executable "C:\Program Files\Adobe\Adobe Photoshop 2024\Photoshop.exe"
```

Run the standalone single-task entry point:

```powershell
python run_single_example.py --task-path tasks\001
```

PSBench intentionally runs tasks sequentially. Multiple agents or tasks must not control the same desktop Photoshop instance in parallel.

## Runtime Sequence

For every task, PSBench:

1. Starts or attaches to the exact configured Photoshop installation.
2. Closes documents left by the previous task without saving them.
3. Copies the START image to a temporary working file.
4. Opens the working copy and selects the Move Tool as the initial tool state.
5. Lets Claude Computer Use interact with Photoshop.
6. Exports the active rendered document to `results/<id>/<id>_result.png`.
7. Calls `env.evaluate()` and runs the task-specific visual rubric.
8. Writes an English evaluation report and aggregate benchmark results.
9. Closes the task document and removes the temporary working copy.

The original START image is never opened for editing, so an agent-initiated save cannot overwrite the benchmark asset.

## Photoshop Crash Recovery

PSBench checks the configured Photoshop process every 0.5 seconds. If the process disappears:

1. The damaged session is not exported or evaluated.
2. The current environment and Agent instance are discarded.
3. Photoshop is started again.
4. A new working copy is created from the original START image.
5. The current task restarts from its first step.

The default limit is two crash retries per task and can be changed with:

```powershell
python run.py --max-crash-retries 2
```

If Photoshop crashes while an API request is already in flight, recovery starts immediately after that request returns. The returned action is not executed against a missing Photoshop process.

## Outputs

Candidate images and per-task judge reports:

```text
results/<task-id>/
```

Aggregate JSON, CSV, and individual task records:

```text
benchmark_results/
```

These directories, local logs, API credentials, caches, and temporary working files are excluded from version control.

## Evaluation Policy

- Every rubric is task-specific.
- Every criterion must pass.
- Only visible final-image properties are considered.
- The END reference image is never provided to the runtime judge.
- No numeric score is returned.
- Every report summary and failure reason must be in English.
- Judge responses containing non-English or non-ASCII report text are rejected and retried.

For reproducible comparisons, report:

- PSBench revision
- Claude model and Computer Use tool version
- Judge model and endpoint implementation
- Photoshop version and executable path
- Windows version
- Display resolution and scaling

## Known Limitations

- Photoshop and an interactive Windows desktop session are required.
- Photoshop UI language, workspace layout, dialogs, plugins, and version can affect Agent behavior.
- API proxies may not implement provider beta APIs exactly like official endpoints.
- Visual LLM evaluation may vary across models and providers.
- The current environment evaluates the active rendered document, not Photoshop's internal editing structure.

## Security Checklist

Before publishing a fork or experimental branch:

- Never commit API keys, tokens, request headers, or private proxy URLs.
- Rotate any credential that was previously stored in a local file or commit.
- Search the complete Git history, not only the current working tree.
- Exclude logs, generated results, caches, and calibration reports.
- Do not publish task images unless their redistribution terms permit it.

## License

Add a code license before publication. Task images may require separate attribution and licensing terms.

