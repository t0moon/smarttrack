# Tracking LangGraph Demo

用于根据历史埋点表和需求文档，自动生成新埋点 Tracking 文件。

## 功能概览

- 读取需求文档（可选附带需求截图）
- 分析历史埋点表结构和字段风格
- 生成可复用模板与规则文件
- 产出新的埋点 Excel 和事件说明文档

## 目录结构

```text
.
|-- main.py
|-- pyproject.toml
|-- requirements.txt
|-- samples/
|   |-- historical_tracking.csv
|   `-- requirement.md
`-- src/tracking_graph/
    |-- graph.py
    |-- models.py
    |-- nodes.py
    |-- state.py
    `-- utils/
        |-- io.py
        `-- vision_llm.py
```

## 环境要求

- Python `>=3.10`
- 依赖见 `requirements.txt`（或 `pyproject.toml`）

## 快速开始

```bash
pip install -r requirements.txt
pip install -e .
python main.py --requirement-doc samples/requirement.md --history-file samples/historical_tracking.csv --output-dir outputs/demo_run
```

默认是交互式规则确认模式，执行到规则抽取后会暂停，等待你确认模板名称再继续。

## 常用命令

指定模板生成：

```bash
python main.py --requirement-doc samples/requirement.md --history-file samples/historical_tracking.csv --template-name kind:click --output-dir outputs/demo_run
```

批量模式（跳过交互确认）：

```bash
python main.py --requirement-doc samples/requirement.md --history-file samples/historical_tracking.csv --output-dir outputs/demo_run --auto-confirm-rules
```

带需求截图（可选）：

```bash
python main.py --requirement-doc samples/requirement.md --requirement-images path/to/a.png path/to/b.png --history-file samples/historical_tracking.csv --output-dir outputs/demo_run
```

## 参数说明

- `--requirement-doc`：需求文档路径（必填）
- `--requirement-images`：需求截图路径列表（可选）
- `--history-file`：历史埋点表路径（csv/xlsx，必填）
- `--output-dir`：输出目录，默认 `outputs`
- `--templates-dir`：规则和模板目录，默认 `templates`
- `--template-name`：模板名，默认 `auto`，也支持 `kind:*`、`event:*`
- `--auto-confirm-rules`：开启后跳过交互确认

## 输出文件

当需求文档是 `samples/requirement.md` 时，规则文件会落在 `templates/samples/` 目录：

- `templates/samples/template_spec.json`
- `templates/samples/template_library.json`
- `templates/samples/extracted_rules.json`

运行输出落在 `--output-dir` 指定目录：

- `new_tracking_file.xlsx`
- `tracking_event_doc.md`
- `run_summary.json`

## 可选环境变量（截图理解）

- `OPENAI_API_KEY`：使用 `--requirement-images` 时必需
- `OPENAI_BASE_URL`：可选，兼容 OpenAI 接口的网关地址
- `OPENAI_VISION_MODEL`：可选，默认 `gpt-5.5`

可写入项目根目录 `.env`，`main.py` 会自动加载。

## 工作流节点

1. `parse_inputs`
2. `analyze_historical_tracking`
3. `confirm_rules`
4. `generate_new_tracking`
5. `validate_and_export`
6. `export_event_document`
7. `save_summary`
