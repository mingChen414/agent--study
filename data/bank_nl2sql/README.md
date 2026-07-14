# 银行业 NL2SQL 开发数据集

本目录由《基于大模型与 NL2SQL 的银行业智能问数系统构建与应用_数据集.xlsx》规范化生成，用于 SQL Agent 的本地开发、执行评测和语义目录构建。

## 数据概览

| 内容 | 数量/范围 |
|---|---:|
| 匿名农商行机构 | 13 家 |
| 银行业指标 | 21 个 |
| 衍生维度口径 | 10 条 |
| 指标值 | 132,678 条 |
| 数据日期 | 2024-12-31 至 2026-04-30，共 486 天 |
| 问答样例 | 200 条：训练 120、验证 40、测试 40 |
| 难度分布 | 简单 40、普通 100、复杂 60 |

指标值数据完整覆盖 `486 × 13 × 21` 个“日期-机构-指标”组合，无空值、重复主键、未知机构或未知指标。

## 文件说明

| 文件 | 用途 |
|---|---|
| `organizations.csv` | 机构编号与匿名机构名称 |
| `metrics.csv` | 指标定义、单位、比率标记、排名方向和增幅适用性 |
| `derived_dimensions.csv` | 较年初、较上季、全省均值、排名等业务口径 |
| `metric_values.csv.gz` | 规范化指标事实表；gzip 压缩的 UTF-8 CSV |
| `questions.csv` | 训练/验证/测试问题及预期答案，仅用于评测，不导入查询数据库 |
| `semantic_catalog.json` | SQL Agent 可用对象、Join 和业务语义规则 |
| `semantic_aliases.json` | 人工维护的指标、机构和派生维度同义词；不由源工作簿自动生成 |
| `manifest.json` | 版本、来源哈希、数据量和各文件 SHA-256 |

源工作簿中的 `指标名称` 在事实表内属于冗余字段，规范化时已移除，以 `metric_code` 关联 `metrics.csv`。所有指标值均保留为数值，单位由指标维表提供。

## 构建开发数据库

在项目目录执行：

```powershell
python scripts/load_sql_agent_dev_db.py
```

默认生成 `backend/data/sql_agent_dev.db`。该文件属于本地生成物，已被项目 `.gitignore` 排除。构建采用临时文件和原子替换，每次执行都会完整替换旧的 SQL Agent 开发数据库。

查询数据库只包含：

- `organizations`
- `metrics`
- `derived_dimensions`
- `metric_values`
- `v_metric_values`
- `dataset_metadata`

`questions.csv` 不会导入数据库，避免 SQL Agent 在执行评测时直接读取预期答案。

## 从源工作簿重新生成

```powershell
python scripts/build_bank_nl2sql_dataset.py `
  --source "C:\path\to\基于大模型与NL2SQL的银行业智能问数系统构建与应用_数据集.xlsx" `
  --output data\bank_nl2sql
```

重新生成后必须核对 `manifest.json`，并重新运行数据库加载与测试。

`semantic_aliases.json` 属于应用层受控语义配置，不属于原始数据集的生成物，
重新构建数据集时会保留。新增别名必须经过唯一性和目标编码校验，不能让同一
别名静默指向多个标准实体。

## 数据边界

- 机构名称使用 A-M 匿名化标识，数据中不含客户姓名、证件号、账号等个人敏感字段。
- 数据用于开发和评测；实际使用仍须遵循源数据提供方的授权与赛事/材料条款。
- SQL Agent 运行时只允许访问语义目录白名单对象，不允许读取 `questions.csv` 或其他评测答案。
