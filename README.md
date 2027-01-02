# 全球历史地震 · 3D 地球

在三维地球上展示 1900 年至今全球 **M ≥ 5.5** 的历史地震：**位置**（经纬度）、**深度**（颜色 + 向地心延伸的柱长）、**震级**（点/柱的尺寸）；地球表面叠加一层粗粒度的陆地地形等高线（可关闭）。地球底图使用无地名标注的自然地理晕渲图（蓝色海盆地形 + 陆地高程设色），球体保留半透明材质。本地 Web 应用，浏览器打开即用，无需 Node.js 或构建步骤。

![tech](https://img.shields.io/badge/Python-3.x-3776ab) ![tech](https://img.shields.io/badge/Three.js-r170-000000)

[![Stars](https://img.shields.io/github/stars/DavidShiang/earthquake-globe?style=flat&logo=github&label=Stars&color=f5c542)](https://github.com/DavidShiang/earthquake-globe/stargazers)
[![Forks](https://img.shields.io/github/forks/DavidShiang/earthquake-globe?style=flat&logo=github&label=Forks&color=58a6ff)](https://github.com/DavidShiang/earthquake-globe/forks)
[![Watchers](https://img.shields.io/github/watchers/DavidShiang/earthquake-globe?style=flat&logo=github&label=Watchers&color=3fb950)](https://github.com/DavidShiang/earthquake-globe/watchers)
[![Visitors](https://visitor-badge.laobi.icu/badge?page_id=DavidShiang.earthquake-globe&left_color=555555&right_color=0a84ff&left_text=Visitors)](https://github.com/DavidShiang/earthquake-globe)

## 仓库统计

[![仓库统计趋势](stats/trends.svg)](stats/history.csv)

- **实时徽章**：顶部 Stars / Forks / Watchers 来自 shields.io 的 GitHub API，Visitors 为第三方访问计数器（每次加载 README 时 +1，受图片缓存影响为近似值）
- **逐日历史**：由 [`.github/workflows/stats.yml`](.github/workflows/stats.yml) 每天 23:41 UTC 自动运行 [`scripts/update_stats.py`](scripts/update_stats.py) 采集并提交
  - Stars / Forks / Watchers / Open Issues：来自 GitHub 仓库 API
  - 每日访问量（Views）与克隆数（Clones）：来自 GitHub Traffic API（仅返回最近 14 天，脚本每次运行时按日期合并进历史，长期累积）
- **数据文件**：[`stats/history.csv`](stats/history.csv)（逐日历史）、[`stats/latest.json`](stats/latest.json)（最新快照）、[`stats/trends.svg`](stats/trends.svg)（上方趋势图）
- **关于 Traffic API**：它要求仓库写权限，Actions 默认的 `GITHUB_TOKEN` 无权读取；如需在自动任务中采集 Views/Clones，请在仓库 **Settings → Secrets and variables → Actions** 添加名为 `TRAFFIC_TOKEN` 的 Secret（经典 PAT 勾选 `repo`，或 Fine-grained PAT 对本仓库授予 `Administration: read`）。未配置时自动任务只会记录 Stars/Forks/Watchers 等仓库数据，不会新增 Views/Clones（已采集的历史仍会保留并展示）；也可在本机执行 `python scripts/update_stats.py` 手动更新（自动读取 `TRAFFIC_TOKEN` / `GITHUB_TOKEN` / `GH_TOKEN` 环境变量，未设置时回退到 git 凭据管理器中已登录的 GitHub 凭据，并补齐最近 14 天的 Views/Clones）

## 数据

- **来源**：[USGS FDSN Event Web Service](https://earthquake.usgs.gov/fdsnws/event/1/)（ComCat 目录，公开数据、无需密钥）
- **口径**：1900-01-01 至今，`minmagnitude=5.5`，按 5 年分片拉取（单次响应上限 20,000 条，超限自动二分），按事件 `id` 去重
- **当前快照**：2027-01-01 拉取，共 **39,952** 条事件（1900-01-05 → 2026-12-31）：
  - 天然地震 **39,701** 条（USGS `type = earthquake`）
  - USGS 标注的非天然事件 **251** 条：核试验 243、其他爆炸 7、火山喷发 1 —— 默认隐藏，可在左侧「非天然事件」开关中逐类显示
- **深度缺失**：224 条早期事件没有深度记录，以灰色显示、不绘制深度柱
- 注意：USGS 目录在 20 世纪早期（尤其 1900–1960 年代）的完整性随时间递减，震级/深度精度也随年代不同

## 快速开始

```powershell
# 1. 安装依赖（仅数据抓取用到 requests；服务器与前端零依赖）
python -m pip install -r requirements.txt

# 2. 抓取并清洗数据（已缓存 data/raw，可重复运行；--force 强制重下）
python scripts/fetch_usgs.py

# 3. 生成前端数据包 web/data/earthquakes.json.gz
python scripts/build_dataset.py

# 4. 启动本地服务并自动打开浏览器（默认 127.0.0.1:8765）
python server.py
```

`server.py` 会优先使用 8765 端口，被占用时自动顺延；`--port 9000` 指定起始端口，`--no-open` 不自动开浏览器。

> 前端是纯静态站点，也可以不经过 `server.py`，直接用 `python -m http.server 8000 --directory web` 预览，或部署到 GitHub Pages（见下文）。

## 部署到 GitHub Pages

`web/` 目录是完整的静态站点（无后端、全部相对路径、无需构建），仓库已带 GitHub Actions 工作流 `.github/workflows/pages.yml`：推送到 `main` / `master` 即自动部署；每次部署会先尝试从 USGS 拉取最新目录并重建数据包（失败则回退到仓库内的 `web/data/earthquakes.json.gz` 快照），此外每周一自动刷新一次数据。

1. 在 GitHub 上新建一个空仓库（例如 `earthquake-globe`，不要勾选 README / .gitignore）。
2. 在项目目录执行（替换 `<用户名>` 与仓库名）：

   ```powershell
   git add .
   git commit -m "3D earthquake globe with GitHub Pages deployment"
   git branch -M main
   git remote add origin https://github.com/<用户名>/<仓库名>.git
   git push -u origin main
   ```

3. 打开仓库 **Settings → Pages → Build and deployment**，把 **Source** 设为 **GitHub Actions**。若推送后没有自动触发，到 **Actions** 页手动运行一次 `Deploy to GitHub Pages`。
4. 等待 workflow 完成后，站点地址为 `https://<用户名>.github.io/<仓库名>/`。

要点：

- 工作流上传 `web/` 作为站点根目录；`web/data/earthquakes.json.gz` 快照需要提交进仓库（`.gitignore` 已放行，仅忽略 `data/raw/` 与 `data/earthquakes.csv`）。
- 首次启用 Pages 或修改工作流后，如果部署报 "Pages is not enabled"，确认上一步的 Source 已选为 GitHub Actions 再重跑。
- 不想用 Actions 也可以把 `web/` 目录原样部署到任何静态托管（Netlify、Cloudflare Pages、对象存储等），无需任何服务端逻辑。

## 交互

| 操作 | 效果 |
|---|---|
| 拖拽 / 滚轮 | 旋转、缩放地球（右键平移已禁用） |
| 鼠标悬停 | 显示该次地震：震级、地点、深度、UTC 时间、经纬度 |
| 最低震级 | 过滤掉低于该震级的事件 |
| 深度范围 | 两个滑块限定深度区间；注意只有区间为完整 0–700 km 时才显示"深度未知"的灰色事件 |
| 深度柱夸张 | 深度柱长度的夸张系数（×1 – ×6，默认 ×3） |
| 非天然事件 | 三个独立开关：核试验（白）、其他爆炸（品红）、火山喷发（青）；默认全部隐藏。显示时统计面板的「当前显示 / 总事件」会同步加上这些事件 |
| 深度柱 / 地表散点 | 分别显示或隐藏两类图形 |
| 等高线 | 显示或隐藏地球表面的陆地地形等高线（默认显示） |
| 自动旋转 | 地球缓慢自转，可随时关闭 |
| 时间轴 | 累积显示截至某日期的事件；拖动滑块浏览历史，或点击 ▶ 播放 1900 → 今天 的累积动画（约 16 秒） |
| 重置筛选 / 重置视角 | 恢复默认状态 / 回到初始视角（西太平洋） |

## 视觉编码

- **位置**：球面上的经纬度点（`lat/lon → 球面三维坐标`，与地球贴图 UV 对齐）
- **深度**（0–700 km）：渐变配色 + 向地心延伸的圆柱
  - 色标：`0 红 → 70 橙 → 150 黄 → 300 绿 → 500 蓝 → 700 紫`（缺失深度为灰）
  - 柱长：`深度 / 6371 km × 地球半径 × 夸张系数`，从地表沿径向指向地心
  - 地球表面使用半透明材质（不透明度 0.82），使球体内部的深度柱可见
- **震级**：地表点半径与深度柱粗细随震级增大
- **等高线**：基于地形起伏图 `vendor/textures/earth-topology.png`（灰度 0 = 海面、255 = 最高峰）生成的陆地等高线
  - 降采样到 400 × 200 粗网格（约 0.9°），用 Marching Squares 提取 6 级等高线（相对高度阈值 20 / 45 / 80 / 120 / 165 / 210），越高的等高线颜色越亮
  - 绘制在球面上方 0.12 单位处，半透明线段、不做光照；仅为地形起伏示意，不对应具体海拔米数；可直接关闭
- **非天然事件**：按 USGS `type` 单独着色（核试验 `#f4f6fb`、其他爆炸 `#ff5ce1`、火山喷发 `#00e0c6`），只绘制地表点、不绘制深度柱；悬停提示会标明类别

## 目录结构

```
.
├─ .github/workflows/
│  ├─ pages.yml            # GitHub Pages 自动部署（含可选的数据刷新）
│  └─ stats.yml            # 每日采集 Star/Fork/Watcher/访问量并更新 stats/ 与趋势图
├─ scripts/
│  ├─ fetch_usgs.py        # 分片抓取 USGS + 缓存 + 去重清洗 → data/earthquakes.csv
│  ├─ build_dataset.py     # 清洗结果 → web/data/earthquakes.json.gz（原子写入）
│  ├─ build_basemap.py     # 一次性工具：拼接 Esri World Physical Map 瓦片并重投影 → 地球底图 JPG
│  └─ update_stats.py      # 采集 GitHub 仓库统计 → stats/history.csv、latest.json、trends.svg
├─ stats/                  # 仓库统计历史（入库，由 stats.yml 每日提交）
│  ├─ history.csv          # 逐日：stars, forks, watchers, open_issues, views, unique_views, clones, unique_clones
│  ├─ latest.json          # 最新快照（徽章 / 外部工具可读取）
│  └─ trends.svg           # README 内嵌的统计趋势卡片
├─ data/
│  ├─ raw/                 # 原始分片 CSV 缓存（可删除重建，不入库）
│  ├─ raw/fetch_meta.json
│  └─ earthquakes.csv      # 清洗后的完整目录（中间产物，不入库）
├─ web/                    # ← GitHub Pages 部署的静态站点根目录
│  ├─ index.html
│  ├─ favicon.svg
│  ├─ css/style.css
│  ├─ js/app.js            # Three.js 场景、数据层、等高线、筛选/时间轴/拾取
│  ├─ data/earthquakes.json.gz   # 预构建数据快照（入库，约 0.97 MB）
│  └─ vendor/              # three.module.js (r170)、OrbitControls、地球底图（无地名）/地形凹凸图/星空贴图
├─ server.py               # 本地静态服务（零依赖替代品：python -m http.server --directory web）
├─ requirements.txt
└─ README.md
```

## 技术说明

- **前端**：原生 ES Modules + Three.js r170（已本地化到 `web/vendor/`，离线可用）
  - 40k 个事件用两个 `InstancedMesh` 一次绘制：八面体地表点 + 沿径向定向的圆柱（筛选/时间轴切换时不可见实例写入零矩阵）
  - 悬停拾取不使用 4 万实例逐个射线检测，而是"射线求交地球 → 在可见事件中按角距离找落在点半径内的最近者"，毫秒级响应
  - 深度柱采用实例矩阵直接写入，筛选/时间轴动画时整批重建仅数毫秒；时间轴播放期间按 50 ms 节流
  - 等高线在启动时由同一张地形图在浏览器内用 Canvas 降采样 + Marching Squares 生成（约 1.2 万条线段），作为独立 `LineSegments` 加入场景，开关只切换 `visible`
- **数据格式**：`{"meta": {...}, "rows": [[timeMs, lat, lon, depthKm|null, mag, place, typeCode], ...]}`，`typeCode`：`0` 天然地震、`1` 核试验、`2` 其他爆炸、`3` 火山喷发
- **数据加载（纯静态可用）**：前端直接请求预压缩的 `data/earthquakes.json.gz`（约 0.97 MB，未压缩约 2.85 MB），在浏览器内用 `DecompressionStream('gzip')` 解压；若托管方已通过 `Content-Encoding` 解压则按纯 JSON 直接解析。因此 GitHub Pages、`python -m http.server`、`server.py` 都能直接运行，无需服务端做 `.gz → .json` 映射
- **贴图**：
  - 地球底图 `vendor/textures/earth-physical.jpg`（4096 × 2048 等距圆柱投影）：由 [`scripts/build_basemap.py`](scripts/build_basemap.py) 拼接 **Esri World Physical Map** 的 z4 瓦片（256 张）并重投影、轻度调色得到；只含海盆地形与陆地高程设色，**不绘制任何地名、国界或城市标注**；球体仍使用半透明 `MeshPhongMaterial`（不透明度 0.82），便于看到内部深度柱
  - 地形起伏图 `vendor/textures/earth-topology.png`：用于凹凸贴图与等高线生成
  - 星空背景 `vendor/textures/night-sky.png`
  - 底图来源：Esri World Physical Map（Natural Earth physical map / US National Park Service）

## 自定义数据范围

```powershell
python scripts/fetch_usgs.py --min-mag 4.5 --start-year 1970
python scripts/build_dataset.py
python server.py
```

抓取脚本会自动把过大的时间窗二分，无需手工调整分片。注意前端文案与深度色标假定 M ≥ 5.5、深度 0–700 km；如更改口径，按需调整 `web/js/app.js` 中的 `DEPTH_STOPS` 与 `web/index.html` 的说明文字。

## 常见问题

- **地图贴图/地球不显示但界面正常**：确认通过 HTTP 访问（`python server.py` 或 `python -m http.server 8000 --directory web`），不要用 `file://` 直接打开（ES Module / fetch 会被浏览器拦截）
- **重新抓取**：删除 `data/raw/` 或加 `--force`；只更新最新分片可删掉最后一个 `usgs_M5.5_2025_2027.csv`
- **端口占用**：`python server.py --port 9100`
- **仓库统计没有更新 / Views 为 0**：到 **Actions → Update repo stats** 手动运行一次；Views/Clones 需要仓库 Secret `TRAFFIC_TOKEN`（见上文「仓库统计」），未配置时仍会正常记录 Stars/Forks/Watchers。本机可执行 `python scripts/update_stats.py` 手动刷新（自动使用 git 凭据管理器里已登录的 GitHub token）
