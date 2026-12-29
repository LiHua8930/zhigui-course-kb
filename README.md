# 知轨 · 通用课程知识库（前置知识导航与溯源问答）

一个**通用**课程知识库平台：导入任意课程的教材资料，自动解析成章节/页面/段落，构建知识点及其前置依赖关系，并提供**教材检索、溯源问答、引用原文定位、前置知识推荐、知识依赖图、学习路径推荐**。

> 高中物理只是内置的示例课程（用于功能验证），你可以用它建立任何课程：高等数学、数据结构、计算机网络……

---

## 直接下载安装包

在 [Releases](https://github.com/LiHua8930/zhigui-course-kb/releases) 页面可直接下载：

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows | `ZhiGui-<版本>-win-x64.exe` | 单文件绿色版，双击即以原生窗口打开（无需浏览器） |
| Android | `zhigui-<版本>-android.apk` | 默认离线内置版；点右上角「服务器」可切换为联网完整版 |

> Windows 版数据保存在 `%LOCALAPPDATA%\ZhiGui`，首次启动自动装载内置示例课程。
> APK 为自签名，需在系统设置中允许「安装未知来源应用」后再安装。

---

## 知识依赖图（重点）

系统把知识点之间「**A 是 B 的前置知识**」的关系建模为**有向图**，自动做环检测与拓扑排序，
并用 Canvas + 三维透视投影实时渲染。支持 **拖动旋转 / 滚轮缩放 / 右键或 Shift 拖动平移 / 点击节点切换中心**，
提供「**局部视图**」与「**全局视图**」两套视角。

### 一、局部图 · 一个知识点的前置与后续

[![局部依赖图](docs/dependency-graph-local.svg)](docs/dependency-graph-local.svg)

- **中心知识点**居中，**左侧为直接前置、右侧为直接后续**，一眼看清某个知识点的掌握条件；
- 前置全部掌握后节点**点亮**（实心绿点），未满足的用虚线灰点表示；
- 适合课前补漏：在学习新知识前，先顺着左侧把缺的前置补齐。

### 二、全局图 · 整门课的知识结构

[![全局依赖图](docs/dependency-graph-global.svg)](docs/dependency-graph-global.svg)

- 全部 **165 个知识点、286 条前置依赖**一次铺开，采用**黄金角螺旋**分布，避免正面观察时前后节点重叠；
- 圆点越大表示越靠近视野中心，并可按**书籍范围**过滤；
- 选中某个知识点后，它的前置（蓝）与后续（橙）会从整张网络里高亮出来，方便定位它在课程中的位置。

> 点击图片即可打开原图。两张均为**矢量 SVG**，可无限放大而不失真。

### 三、两种视角的分工

| 维度 | 局部图（当前视图） | 全局图 |
| --- | --- | --- |
| 节点范围 | 焦点 + 直接前置 + 直接后续 | 全部知识点（可按书籍过滤） |
| 布局方式 | 中心居中，左前置右后续纵向均分 | 黄金角螺旋平铺，半径决定景深 |
| 依赖筛选 | 仅前置 / 仅后续 / 未满足 / 强度 | 同上，另加「书籍范围」 |
| 计数信息 | 当前可见节点 · 依赖 · 已点亮 | 全量节点 · 依赖 · 已点亮 |
| 适用场景 | 看单个知识点的掌握条件 | 看整门课的结构与全局依赖网 |

### 四、在线交互式演示

上面两张是静态快照。想要**真实拖动旋转、滚轮缩放**，可打开在线演示：

**<https://lihua8930.github.io/zhigui-course-kb/>**

> 若链接暂时打不开，请在仓库 **Settings → Pages** 里把 Source 设为**默认分支的 `/docs` 目录**，稍后再访问；
> 也可以直接用浏览器打开仓库 `docs/index.html`（纯静态页，无需后端）。

---

## 一、功能一览

| 模块 | 说明 |
| --- | --- |
| 账号体系 | 支持**注册 / 登录 / 游客**三种方式；口令用 `PBKDF2-HMAC-SHA256`（20 万轮）加盐哈希存储，登录令牌经 `HMAC-SHA256` 签名、30 天有效 |
| 数据隔离 | 每个账号**只能看到和管理自己的课程与资料**；内置示例课程对所有登录用户只读 |
| 本地存储 | 资料默认保存在服务端本地，注册账号与游客都可导入试用、不设额度拦截；上传后只保留解析出的文本与知识点，**原始文件不会留在服务器上**。游客数据随游客账号保留，注册后自动升级保留；100 MB「云空间」仅为参考用量 |
| 服务器云盘 | 注册用户可在「资料与标注」页**手动**把整门课程打包同步到服务器个人云盘（zip：教材原文 + 知识点/依赖 JSON + 完整课程库），支持下载与删除；面板显示已用 / 总额度 / 剩余（`CKB_QUOTA_MB` 参考值，不拦截同步）；游客无云盘，数据按账号隔离 |
| 多课程管理 | 新建、重命名、改分类、删除课程；不同账号的课程数据完全隔离 |
| 课程搜索与分类 | 课程列表支持按名称 / 分类搜索与筛选，可按分类归档 |
| 回收站 | 删除的课程先进入回收站，可随时恢复或彻底删除；公共课程不能删除，但可以「移除」——只从自己的列表消失，随时可恢复显示 |
| 内置使用指南 | 界面右上角「使用指南」，首次进入自动弹出，说明三种用法与上手步骤 |
| 资料导入 | 支持 `PDF` / `PPTX` / `TXT` / `Markdown`；PPTX 会读取正文、表格、图表、SmartArt、组合形状与演讲者备注 |
| 教材解析 | 自动切分章节、页面、段落，识别公式段落；PPT 按项目符号逐条成段 |
| 知识点自动抽取 | 上传资料后自动生成知识点：配了大模型 Key 用 LLM 抽取，否则用离线规则（标题层级 + 定义句式）回退 |
| 知识点管理 | 增删知识点，与教材段落建立多对多映射 |
| 依赖关系 | 自动按「同段落共现 / 章节顺序」推断前置依赖，构成有向图并自动检测环、拓扑排序 |
| 混合检索 | BM25 关键词召回 + 向量相似度召回，RRF 融合排序 |
| 溯源问答 | 回答附带引用编号，可点击跳转到教材原文位置 |
| 前置导航 | 回答时自动给出该问题涉及知识点的前置知识卡片 |
| 学习路径 | 结合掌握情况生成个性化学习顺序 |
| 效果评测 | 引用定位准确率、可解析率、前置识别质量、P95 耗时 |

**离线可用**：不配置任何 API Key 也能完整运行（问答使用抽取式回答 + 字符 n-gram 哈希向量），不依赖显卡。

---

## 二、环境要求

- Python **3.10 ~ 3.12**（推荐 3.12）
- 无需数据库服务，数据存放在本地 `SQLite` 文件
- 可选：Docker（用于容器化部署）

---

## 三、快速开始（本地）

### 1. 拉取项目

```bash
git clone https://github.com/LiHua8930/zhigui-course-kb.git
cd zhigui-course-kb
```

国内网络访问 GitHub 较慢时，可改用 Gitee：

```bash
git clone https://gitee.com/LiHua8930/zhigui-course-kb.git
cd zhigui-course-kb
```

### 2. 创建虚拟环境并安装依赖

**Windows（PowerShell）**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS / Linux**

```bash
python3 -m venv .venv
./.venv/bin/pip install -U pip
./.venv/bin/pip install -r requirements.txt
```

> 安装慢可用国内镜像：
> `-i https://pypi.tuna.tsinghua.edu.cn/simple`

### 3. 启动服务

```bash
# Windows
.\.venv\Scripts\python.exe run.py serve

# macOS / Linux
./.venv/bin/python run.py serve
```

浏览器打开 **http://127.0.0.1:8000** 即可看到界面。**首次进入需先登录**：注册一个账号，或点「以游客身份进入」先体验（游客数据会保留，注册后自动升级为正式账号）。

首次启动会自动完成数据库初始化和示例课程装载（高中物理：知识点 + 前置依赖 + 示例教材）。

指定端口或允许局域网访问：

```bash
python run.py serve --host 0.0.0.0 --port 8018 --reload
```

### 4. 创建你自己的课程

1. 打开首页 → **新建课程**（例如「数据结构」）。
2. 进入该课程 → **资料管理** → 上传教材文件。
3. 系统自动解析落库、建立检索索引，并**自动抽取知识点与前置依赖**（配了 LLM Key 用大模型，否则离线规则），依赖图随即生成。
4. 在 **知识点** 中补充/修改知识点，维护前置依赖。
5. 到 **问答** 中提问，查看引用原文、前置知识与学习路径。

---

## 四、命令行用法

`run.py` 提供四个子命令：

```bash
python run.py serve                # 启动 Web 服务
python run.py seed [--force]       # 装载种子数据（--force 可强制重新导入教材）
python run.py import <文件或目录>   # 导入资料，支持 pdf/pptx/txt/md
python run.py eval [--limit N]     # 运行效果评测并输出报告
```

导入示例：

```bash
python run.py import ./我的教材/数据结构.pdf
python run.py import ./我的教材/
```

评测报告输出到 `data/eval_report.json`。

---

## 五、运行测试

```bash
# Windows
.\.venv\Scripts\python.exe -m pytest -q

# macOS / Linux
./.venv/bin/python -m pytest -q
```

---

## 六、接入大模型（可选）

**默认零配置即可运行**。若想获得更自然的生成式回答与更强的语义检索，可配置 API Key。

复制配置模板：

```bash
cp .env.example .env      # Windows: copy .env.example .env
```

按需填写 `.env`（环境变量前缀统一为 `CKB_`）：

```ini
# 问答生成：auto | openai | extractive
CKB_LLM_PROVIDER=auto
CKB_LLM_BASE_URL=https://api.deepseek.com/v1
CKB_LLM_API_KEY=你的Key
CKB_LLM_MODEL=deepseek-chat

# 向量化：auto | openai | hash
CKB_EMBED_PROVIDER=auto
CKB_EMBED_BASE_URL=https://api.siliconflow.cn/v1
CKB_EMBED_API_KEY=你的Key
CKB_EMBED_MODEL=BAAI/bge-m3
```

- `auto`：填了 Key 就走线上接口，没填自动回退到离线方案。
- `hash` / `extractive`：强制完全离线，不需要任何 Key。
- `CKB_LLM_BASE_URL` 也可指向本地模型服务（Ollama / vLLM / llama.cpp 的 OpenAI 兼容接口）。

配置优先级：**环境变量 > `config.yaml` > 内置默认值**。

---

## 七、Docker 部署

```bash
docker build -t zhigui .
docker run -d --name zhigui -p 8018:8018 -v zhigui-data:/srv/zhigui/data zhigui
```

访问 http://127.0.0.1:8018 即可。数据通过 `zhigui-data` 卷持久化。

需要 HTTPS + 登录保护 + 自定义域名时，使用 `compose.yaml`（内含 Caddy 反向代理）：

```bash
# 生成登录密码哈希
docker run --rm caddy:2-alpine caddy hash-password --plaintext '你的密码'

# 设置环境变量后启动
export SITE=你的域名
export LOGIN_HASH='上一步输出的哈希'
docker compose up -d
```

---

## 八、部署到 Linux 云服务器

项目自带一键脚本 `install-ubuntu.sh`（适用于 Ubuntu，已在 Ubuntu 24.04 验证）：

```bash
# 1. 把项目上传到服务器后，进入项目目录
cd /home/admin/zhigui

# 2. 执行安装（需要 sudo）
sudo bash install-ubuntu.sh
```

脚本会自动完成：

- 安装 Python 虚拟环境并把依赖装到 `/opt/zhigui`；
- 创建独立系统用户 `zhigui` 运行服务；
- 数据库与上传资料持久化到 `/var/lib/zhigui`；
- 注册 systemd 服务 `zhigui.service`（**开机自启 + 异常自动重启**）；
- 健康检查通过后输出 `ZHIGUI_OK`。

常用运维命令：

```bash
systemctl status zhigui        # 查看状态
systemctl restart zhigui       # 重启服务
journalctl -u zhigui -n 50     # 查看日志
curl http://127.0.0.1:8018/api/health
```

> 脚本默认监听 `0.0.0.0:8018`，因此**必须在云服务器安全组 / 防火墙放行 8018 端口**，手机与外网才能访问。
> 应用层已有账号登录与数据隔离，但令牌经由明文 HTTP 传输仍可能被窃听，**对外公开时建议在服务器上再配置 Caddy/Nginx 反向代理并开启 HTTPS**（可参照 `compose.yaml`）。

---

## 九、目录结构

```
.
├── app/                 # 后端
│   ├── api/routes.py    # HTTP 接口（/api/*）
│   ├── main.py          # FastAPI 应用入口（认证 + 多课程中间件）
│   ├── auth.py          # 账号体系（注册 / 登录 / 游客、令牌签发与校验）
│   ├── config.py        # 配置加载（环境变量 > yaml > 默认）
│   ├── database.py      # SQLite 访问与建表
│   ├── ingest/          # 资料解析与导入（pdf/pptx/txt/md）
│   ├── knowledge/       # 知识点、依赖图算法、映射
│   ├── retrieval/       # BM25 + 向量检索 + RRF 融合
│   ├── qa/              # 回答生成、引用校验、前置卡片
│   ├── learning/        # 学习路径与掌握度
│   └── evaluation/      # 评测指标
├── web/                 # 前端（原生 HTML/CSS/JS）
├── data/seed/           # 示例课程数据（知识点/依赖/教材/测试题）
├── docs/                # 依赖图展示（静态 SVG + GitHub Pages 交互页）
├── scripts/             # 辅助脚本（教材生成、依赖图 SVG、移动版构建等）
├── tests/               # 自动化测试
├── run.py               # 命令行入口
├── install-ubuntu.sh    # Ubuntu 一键部署脚本
├── Dockerfile / compose.yaml / Caddyfile
├── config.yaml          # 主配置
└── .env.example         # 环境变量模板
```

---

## 十、主要接口

前缀均为 `/api`。**除 `/api/health` 与 `/api/auth/*` 外，所有接口都需登录**：登录后把返回的令牌放到请求头 `Authorization: Bearer <token>`；多课程通过请求头 `X-Course-Id` 指定课程（默认 `physics`）。

| 接口 | 说明 |
| --- | --- |
| `POST /api/auth/register` | 注册账号（若当前为游客，则原地升级该账号） |
| `POST /api/auth/login` | 登录，返回令牌 |
| `POST /api/auth/guest` | 以游客身份进入 |
| `GET /api/auth/me` | 查询当前登录用户 |
| `GET /api/health` | 健康检查 |
| `GET /api/stats` | 知识库规模统计 |
| `GET/POST /api/courses` | 课程列表 / 新建课程（`?deleted=true` 回收站，`?hidden=true` 自己移除的公共课程） |
| `POST/DELETE /api/courses/{id}/hide` | 移除 / 恢复显示一门公共课程（只影响自己） |
| `GET /api/storage` | 查询当前账号的本地占用与参考配额（仅展示，`enforced=false`） |
| `POST /api/documents/upload` | 上传并解析教材（仅注册账号；不做额度拦截；原件不入库） |
| `POST /api/courses/{id}/cloud-sync` | 手动把课程打包 zip 备份到服务器个人云盘（仅注册账号） |
| `GET /api/cloud/files` | 当前用户云盘备份列表与总占用 |
| `GET /api/cloud/files/{id}/download`、`DELETE /api/cloud/files/{id}` | 下载 / 删除自己的云盘备份 |
| `GET /api/documents` | 资料列表 |
| `GET/POST/DELETE /api/knowledge-points` | 知识点管理 |
| `POST/DELETE /api/mappings` | 知识点与段落映射 |
| `GET/POST/DELETE /api/dependencies` | 前置依赖管理 |
| `GET /api/graph` | 知识依赖图数据 |
| `POST /api/qa/ask` | 溯源问答 |
| `GET /api/learning-path` | 生成学习路径 |
| `POST/DELETE /api/mastery` | 掌握度标记 |
| `POST /api/evaluate` | 运行评测 |
| `POST /api/experiment/compare` | 对照实验对比 |

完整交互式文档：启动服务后访问 **http://127.0.0.1:8000/docs**。

---

## 十一、常见问题

**Q：启动后页面提示「课程不存在」？**
切换课程时请重新选择课程，或把请求头 `X-Course-Id` 设为你已创建的课程 ID。

**Q：没有 API Key 能用吗？**
可以。默认走离线方案，功能完整，只是回答形式为抽取式而非生成式。

**Q：上传的教材和数据库存在哪？**
本地运行时在 `data/`（`data/app.db` 为数据库）；用 `install-ubuntu.sh` 部署时在 `/var/lib/zhigui`。备份时复制该目录即可。

**Q：端口被占用怎么办？**
换端口启动：`python run.py serve --port 8019`。

**Q：如何备份数据？**
备份 `data/` 目录（或服务器上的 `/var/lib/zhigui`）即可，恢复时放回原位置再重启服务。

**Q：别人能看到我上传的资料吗？**
不能。每个账号只能看到并管理自己创建的课程与资料；内置示例课程对所有人只读，任何人都不能改动它。

---

## 十二、账号体系与数据安全

### 一、三种进入方式

| 方式 | 说明 |
| --- | --- |
| 注册 | 用户名 3–32 位（字母 / 数字 / 下划线 / 中文），密码至少 6 位；用户名不区分大小写、全局唯一 |
| 登录 | 已有账号直接登录，令牌有效期 30 天 |
| 游客 | 一键体验，无需填写任何信息；数据会保留，之后**注册即原地升级**为正式账号，课程与资料全部保留 |

### 二、安全设计

- **口令不明文存储**：使用 `PBKDF2-HMAC-SHA256`（20 万轮、每账号独立随机盐）哈希后才入库，数据库中不保存任何明文口令。
- **令牌自签名**：登录令牌为 `HMAC-SHA256` 签名的紧凑令牌（内含用户 id 与过期时间），签名密钥保存在 `data/.secret`（权限 `0600`，首次运行自动生成）。篡改或过期令牌一律被拒。
- **强制鉴权**：除 `/api/health` 与 `/api/auth/*` 外，所有接口未登录一律返回 `401`。
- **越权防护**：请求指定他人课程时按「课程不存在」返回 `404`（不泄露该课程是否存在），对他人课程执行改名 / 删除返回 `403`。
- **只读公共课程**：内置示例课程（`physics`）对所有用户可见，但任何写操作都被拒绝。
- **不保留原件**：上传的资料解析完立即删除原始文件，服务器上只留解析出的文本、段落与知识点；因此文件无处泄露，也更省磁盘。
- **本地优先、配额仅展示**：资料保存在服务端本地（解析文本与向量），注册账号与游客上传均不设额度拦截；`CKB_QUOTA_MB`（默认 100 MB）只是「云空间」参考数字，`GET /api/storage` 返回累计导入原件大小 `used`、课程目录实际占用 `local`、`enforced=false` 与 `can_cloud`（游客为 false）。游客可建课/上传/问答试用，但云盘备份仅注册用户可用。

### 三、调用示例

```bash
# 1) 注册并拿到令牌
curl -X POST http://127.0.0.1:8000/api/auth/register \
     -H 'Content-Type: application/json' \
     -d '{"username":"alice","password":"secret123"}'

# 2) 带令牌访问自己的课程
curl http://127.0.0.1:8000/api/courses -H 'Authorization: Bearer <上一步的 token>'
```

> 令牌默认保存在浏览器 `localStorage`；如需彻底退出，点界面右上角「退出登录」。
> `data/.secret` 一旦删除，已签发的令牌会全部失效（用户需重新登录），请勿随意删除。
