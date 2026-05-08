# SmartTrack

一个面向产品、数据和研发协作的埋点生成工具。  
它基于历史埋点表和新需求文档，自动产出新的 Tracking Excel 与事件说明文档，减少“反复对齐字段规范”的时间。

## 产品视角：这个工具解决什么问题

在真实业务里，埋点设计常见三个问题：

- 新功能上线节奏快，埋点设计来不及标准化
- 不同同学（产品/数据/研发）对字段命名和触发时机理解不一致
- 每次都从零写埋点文档，容易遗漏历史规范和枚举约束

SmartTrack 的目标是把“历史规范复用 + 新需求映射”流程产品化，让团队更快拿到可落地的埋点方案。

## 目标用户

- 产品经理：快速产出可评审的埋点草案
- 数据分析师：保证事件与属性口径延续历史规范
- 客户端/服务端研发：降低埋点联调前的沟通成本

## 核心价值

- 规范继承：自动分析历史埋点表结构、字段类型、常见枚举与事件块样式
- 自动生成：从需求文档提取候选事件并生成新埋点表
- 可审阅可追踪：同步生成规则文件、事件文档、运行摘要，便于 review 和复盘
- 人机协同：支持交互确认模板，也支持批量自动模式

## 典型使用流程

1. 准备历史埋点表（`csv` 或 `xlsx`）
2. 准备新需求文档（`md`/`txt`，可选补充截图）
3. 运行 SmartTrack 生成埋点草案
4. 业务方审核 `tracking_event_doc.md`
5. 研发落地 `new_tracking_file.xlsx`

## 能力边界（建议提前知晓）

- 这是“高质量初稿生成器”，不是最终真理来源，仍建议人工评审
- 规则判断依赖历史数据质量；历史表越规范，生成结果越稳定
- 截图理解依赖视觉模型能力，关键字段请在需求文本中明确写出

## 快速开始

```bash
pip install -r requirements.txt
pip install -e .
python main.py --requirement-doc samples/requirement.md --history-file samples/historical_tracking.csv --output-dir outputs/demo_run
```

默认是交互确认模式：生成规则后会暂停，等待你确认模板后继续。

## 常用命令

指定模板生成：

```bash
python main.py --requirement-doc samples/requirement.md --history-file samples/historical_tracking.csv --template-name kind:click --output-dir outputs/demo_run
```

批量自动模式（跳过交互确认）：

```bash
python main.py --requirement-doc samples/requirement.md --history-file samples/historical_tracking.csv --output-dir outputs/demo_run --auto-confirm-rules
```

附带需求截图（可选）：

```bash
python main.py --requirement-doc samples/requirement.md --requirement-images path/to/a.png path/to/b.png --history-file samples/historical_tracking.csv --output-dir outputs/demo_run
```

## 参数说明

- `--requirement-doc`：需求文档路径（必填）
- `--requirement-images`：需求截图路径列表（可选）
- `--history-file`：历史埋点表路径（`csv/xlsx`，必填）
- `--output-dir`：输出目录，默认 `outputs`
- `--templates-dir`：规则和模板目录，默认 `templates`
- `--template-name`：模板名，默认 `auto`，支持 `kind:*`、`event:*`
- `--auto-confirm-rules`：开启后跳过交互确认

## 输出文件

规则文件会输出到：`<templates-dir>/<需求文档父目录名>/`，例如 `templates/samples/`：

- `template_spec.json`
- `template_library.json`
- `extracted_rules.json`

运行结果输出到 `--output-dir`：

- `new_tracking_file.xlsx`
- `tracking_event_doc.md`
- `run_summary.json`

## 可选环境变量（截图理解）

- `OPENAI_API_KEY`：使用 `--requirement-images` 时需要
- `OPENAI_BASE_URL`：可选，兼容 OpenAI 接口网关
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

## 项目结构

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
