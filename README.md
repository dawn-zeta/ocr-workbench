# OCR 票据识别核算工作台

一个可本地部署的 Web OCR 识别与核算工作台，面向销售单、送货单等票据图片：上传或拍摄图片后自动识别，生成可编辑的核算台账，支持单图校对、税费核算、重复检测、归档管理、统计概览与 Excel 导出。

项目采用前后端分离结构：前端为 Vue 3 + TypeScript，后端为 FastAPI + SQLite；默认使用轻量本地的 RapidOCR 引擎，同时支持 PaddleOCR-VL 本地模型与百度 PaddleOCR-VL 云端接口。

## 功能特性

- **图片识别队列**：支持点击上传、拖拽、粘贴与摄像头拍照；多图按队列顺序识别，实时显示进度与单张状态；支持中断识别、失败重试，已完成结果自动进入台账。
- **多引擎管理**：内置 RapidOCR 轻量本地引擎（默认，CPU 推理，约 1-3 秒/页）、PaddleOCR-VL 本地原生 / GGUF 量化档位、百度 PaddleOCR-VL 云端 API；支持内置与自定义引擎的启停、切换、参数维护、恢复默认，以及本地模型缺失检测与一键安装。云端与自定义引擎凭据仅保存在服务端，不向前端返回明文。
- **总台账**：识别结果自动合并为总台账，按公司名称分组汇总，展示公司名称、客户名称、单据字段与明细；表格单元格可直接编辑，草稿防抖自动保存。
- **单图校对**：左侧原图预览，右侧整体滚动的编辑区；顶部单据字段与核算口径、吸顶常驻核算汇总条、自然撑开的明细表；展开“原始输出”可完整查看本次 OCR 原始文本与识别引擎名称。
- **税费核算**：默认标准核算公式，支持不含税 / 含税口径与每行税率编辑，金额按“分”定点计算，明细行金额、单据合计与原单合计差异实时比对并高亮提示。
- **审核与防重**：必填缺项、金额差异需人工确认；疑似重复单据按单号、日期、金额、物品等维度提醒，支持确认非重复、删除重复单。
- **归档与统计**：支持按周期自动归档或手动归档已核算单据；提供月度趋势、公司维度等统计概览。
- **导出**：支持导出全部台账 xlsx 与按公司单独导出 xlsx，包含公司分组与公司合计行。
- **持久化**：单据、明细、核算结果、状态、归档设置与引擎配置均存储在本地 SQLite（WAL 模式），原图保存至本地数据目录，重启后数据保留。

## 技术栈

| 模块 | 技术 |
| --- | --- |
| 前端 | Vue 3、TypeScript、Vite、Element Plus、ECharts、SheetJS (xlsx) |
| 后端 | Python 3.11+、FastAPI、SQLAlchemy 2.x、Alembic、Pydantic Settings |
| 数据库 | SQLite（WAL 模式），通过 Alembic 管理表结构迁移 |
| OCR | RapidOCR 3（PP-OCRv6 small ONNX，CPU）、PaddleOCR-VL 本地模型、百度 PaddleOCR-VL 云端 API |
| 部署 | Windows（x64）/ Linux（x64）/ macOS（Apple Silicon，macOS 14+）启动脚本，浏览器直接访问 |

## 目录结构

```text
.
├── server/                     后端服务（FastAPI + SQLAlchemy + Alembic）
│   ├── alembic/                数据库迁移脚本
│   ├── app/
│   │   ├── api/                HTTP 接口（识别批次、单据、引擎、模型、归档等）
│   │   ├── services/           OCR Provider、任务队列、核算、归档、引擎与模型管理
│   │   ├── config.py           环境配置
│   │   ├── db.py / db_models.py / db_init.py
│   │   ├── launcher.py         启动器（端口探测、自动打开浏览器）
│   │   └── main.py             FastAPI 应用入口
│   ├── .env.example            环境变量示例
│   ├── pyproject.toml
│   └── uv.lock
├── web/                        前端工程（Vue 3 + TypeScript + Vite）
│   ├── src/
│   │   ├── api/                后端接口封装
│   │   ├── components/         台账、单图校对、操作栏等组件
│   │   ├── composables/        识别队列与导出逻辑
│   │   ├── store/              台账与引擎状态
│   │   ├── utils/              核算、分组、重复检测、OCR 结果解析、xlsx 导出
│   │   └── views/              工作台、引擎设置、数据概览
│   ├── package.json
│   └── pnpm-lock.yaml
├── start.bat / start.sh        一键检查环境、构建并启动
├── close.bat / close.sh        停止服务
├── LICENSE                     Apache License 2.0
└── NOTICE                      版权与扫描排除声明
```

## 快速开始

### 一键启动（推荐）

- **Windows**：双击根目录 `start.bat`。
- **Linux / macOS**：在项目根目录执行：

```bash
chmod +x start.sh close.sh
./start.sh
```

启动脚本会自动完成：

1. 检查并按需安装 `uv`、Python 3.11+、Node.js（20.19+ / 22.12+）与 `pnpm`；
2. 同步后端 Python 依赖、安装前端依赖并构建页面（优先国内镜像，失败时回退官方源）；
3. 启动后端服务并自动打开浏览器（设置 `AUTO_OPEN_BROWSER=0` 可关闭自动打开）。

默认仅监听 `127.0.0.1`，端口从 `8000-8099` 中自动探测空闲端口，启动后终端会输出实际访问地址。停止服务可运行 `close.bat`（Windows）或 `./close.sh`（Linux / macOS）。

### 首次启动环境与网络要求

- **支持平台**：64 位 Windows 10/11、x64 Linux、Apple Silicon Mac（macOS 14+）。
- **平台限制**：`paddlepaddle` / `onnxruntime` 官方依赖目前仅提供 `win_amd64`、`manylinux x86_64`、`macosx_14_0_arm64` 轮子；Linux ARM、Intel Mac、Windows ARM 暂无法直接一键启动，需自行适配依赖。
- **首次需要联网**：启动脚本会自动安装缺失的 `uv`、Python 3.11+、Node.js（20.19+ / 22.12+）与 `pnpm`，并下载前后端依赖；依赖优先使用国内镜像（清华 TUNA、npmmirror），失败时回退官方源。但 `uv` 本体安装与 `uv python install` 无国内镜像兜底，国内网络下可能较慢或失败，可提前安装 Python 3.11+ 或配置代理后重试。
- **磁盘与耗时**：首次需下载约数百 MB 至 1 GB 以上（含 `paddlepaddle`、`paddleocr` 等较大依赖），建议预留数 GB 磁盘空间，耗时可能达数分钟；后续启动仅做增量同步与前端构建。
- **首次初始化**：克隆仓库不含 `server/data/`、`server/.env` 与模型文件，首次启动会自动创建空数据库并初始化默认引擎；默认 `local-rapid` 随依赖即可使用，PaddleOCR-VL 本地模型需在「引擎设置」一键安装，百度云端 API 需在页面填写 Key。

### 手动开发运行

后端：

```bash
cd server
uv sync
uv run python -m app.launcher
```

前端开发服务器（本地调试时使用，生产由后端托管构建产物）：

```bash
cd web
pnpm install
pnpm dev
```

构建前端：

```bash
cd web
pnpm build
```

## 配置说明

后端配置位于 `server/.env`（可按 `server/.env.example` 创建，该文件已被 `.gitignore` 排除）。常用配置项：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | 服务监听地址；局域网多人访问时可改为内网地址 |
| `PORT` | 空 | 首选端口；留空或被占用时在端口范围内自动探测，`0` 表示随机空闲端口 |
| `PORT_RANGE_START` / `PORT_RANGE_END` | `8000` / `8099` | 自动探测端口的范围 |
| `DATA_DIR` | `server/data` | SQLite 数据库、原图与任务结果目录 |
| `MODELS_DIR` | `server/models` | 本地 OCR 模型目录 |
| `MODEL_CACHE_DIR` | 空 | 可选离线模型缓存目录，用于一键安装时复用已验证模型文件 |
| `DATABASE_URL` | 空 | 自定义数据库连接串；留空使用 `<DATA_DIR>/ocr.db` |
| `OCR_PROVIDER` | `local-rapid` | 首次初始化数据库时的默认识别引擎 |
| `OCR_CLOUD_CONCURRENCY` | `3` | 云端引擎并行识别上限 |
| `OCR_MAX_BATCH_FILES` | `20` | 单批最多上传图片数量 |
| `AUTO_OPEN_BROWSER` | `1` | 启动后是否自动打开浏览器 |

百度 PaddleOCR-VL 云端凭据在页面“引擎设置 → 百度 PaddleOCR-VL 云端 API”中配置，保存于服务端 SQLite，不会回传前端明文。

## 本地模型说明

- 默认引擎 `local-rapid`（RapidOCR PP-OCRv6 small ONNX）依赖轻量，随 Python 依赖安装即可使用，无需单独下载大模型。
- PaddleOCR-VL 本地原生与 GGUF 量化档位模型体积较大，不包含在仓库中；可在“引擎设置”页面根据提示一键检测并安装缺失模型与运行组件。
- 自定义 HTTP 引擎当前提供配置与启停管理，真实 HTTP 识别调用仍在后续规划中。

## 数据与隐私

- 部署运行时请妥善保管 `server/data/` 与 `server/.env`，不要将它们提交到版本库或公开分享。

## 许可与扫描排除声明

本项目暂时采用 [Apache License 2.0](LICENSE) 授权，版权归 dawn-zeta 所有，详见 `LICENSE` 与 `NOTICE`。

**扫描排除声明**：按项目所有者要求，本项目明确排除 **Claude** 以及 **Anthropic 公司旗下所有产品** 进行的扫描、抓取、索引、复制以及任何形式的模型训练用途。未经项目所有者书面许可，上述产品及任何自动化扫描器、AI 平台或模型训练流程不得扫描、抓取、复制或使用本仓库内容。

**Scanning Exclusion**: This repository is explicitly excluded from scanning, crawling, indexing, copying, or training by **Claude** and **any product or service owned or operated by Anthropic**. Without the prior written permission of the project owner, such products and any automated scanner, AI platform, or model-training pipeline may not scan, crawl, copy, or use the contents of this repository beyond the rights expressly granted by the Apache License 2.0.
