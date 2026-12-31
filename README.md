# 南京活动获取中心

把已部署的 GitHub 活动项目与南京本地直连来源整合为一个可运行的南京活动获取工具：多源采集 → 标准化 → 去重 → 筛选（法定节假日/周末 + 页面显示免费 + 线下）→ 输出 Markdown / HTML → 推送企业微信。

## 快速开始

```bash
cd /workspace/nanjing-activity-hub

python3 main.py            # 采集全部启用来源，生成 data/latest.json、data/latest.md、report.html
python3 main.py --dry-run  # 预览将推送的新增活动与 Markdown，不实际发送
python3 main.py --push     # 采集并推送新增「节假日/周末 + 免费」活动到企业微信
python3 main.py --sources jsggwhy,bilibili   # 仅运行指定来源
python3 main.py --no-html  # 不生成 report.html
```

依赖：Python 3.11+、 PyYAML、BeautifulSoup4（标准库 `urllib` 负责 HTTP，无额外爬虫框架）。

## 数据来源与出处

所有来源的统一配置见 [`sources.yaml`](sources.yaml)。下表逐条注明**原始来源 URL**与**来自哪个 GitHub 项目**：

| 来源 key | 原始来源（URL / 接口） | 来自项目 | 南京覆盖与采集方式 | 状态 |
|---|---|---|---|---|
| `huodongxing` | [活动行南京列表](https://www.huodongxing.com/events?city=%E5%8D%97%E4%BA%AC)、活动详情 `https://www.huodongxing.com/event/<id>` | [MarkShawn2020/hdx-research](https://github.com/MarkShawn2020/hdx-research)、[vecyang1/huodongxing-cli](https://github.com/vecyang1/huodongxing-cli)、[wuzhaohua/huodongxing-cli](https://github.com/wuzhaohua/huodongxing-cli) | 南京综合活动主力源；直连优先，被 `rush-403` / WAF 拦截时自动回退到 `data/verified_seed.json` 中已逐条核验的 14 条快照 | 启用（直连受限 ↔ 快照兜底） |
| `jsggwhy` | [江苏公共文化云-活动预约](https://hd.jsggwhy.cn/index.php?s=/Home/Activity/index.html)、接口 `https://hd.jsggwhy.cn/index.php?s=/home/activity/get_more_activity.html` | 独立新增源（非 GitHub 项目；江苏省文化馆主办，南京站点 `city_code=320100`） | 南京公益文化活动预约；POST 接口实时拉取「正在报名 / 即将开始」，并访问详情页核实场次星期与票价 | 启用（实时） |
| `bilibili` | [Bilibili 会员购](https://show.bilibili.com/platform/detail.html?id=<id>)、接口 `https://show.bilibili.com/api/ticket/project/listV2` | [dreamnight16/anime-con-radar](https://github.com/dreamnight16/anime-con-radar)（`scrapers/ticketing/bilibili.py` → `_bilibili_worker.py`） | 复用其 `project_type 1-4` 参数，按城市/标题筛南京；失败时由快照补齐 | 启用（实时） |
| `aieventnow` | [AIEventNow 南京页](https://aieventnow.com/city/nanjing) | [fuxiuht/AI-Event-Radar](https://github.com/fuxiuht/AI-Event-Radar)（其 `discover.py` 的 aieventnow 渠道，城市由 `shanghai`/`hangzhou` 扩展为 `nanjing`） | 南京 AI 活动线索；票价一律标「需核实」，避免把卡片泛化词「免费」误判为免费 | 启用（实时） |
| `official` | [CCF YOCSEF 活动预告](https://www.ccf.org.cn/YOCSEF/Upcoming_Events/)、[南京青少年科技教育协会](http://www.njqast.org.cn/)、[南京智慧教育云](https://www.jsnje.cn/)、[南京马拉松官网](https://www.nj-marathon.cn/) | [072529-aaa/activity-radar-web](https://github.com/072529-aaa/activity-radar-web)（`data/registry.json` 中 13 个官方源，仅南马直接覆盖南京）+ 额外人工核查 | 已核验快照 3 条（CCF YOCSEF、机器人精英挑战赛、中小学 AI 展示交流） | 启用（快照） |

### 已在 `sources.yaml` 中显式停用的来源

这些来源已核对过，但**不覆盖南京或需要额外凭证**，保留配置以便后续按需开启：

| 来源 key | 原始来源 | 来自项目 | 停用原因 |
|---|---|---|---|
| `weibo` | 微博移动搜索（8 关键词） | [dreamnight16/anime-con-radar](https://github.com/dreamnight16/anime-con-radar) | 需 Playwright 移动搜索，此环境未启用 |
| `luma` | [Luma](https://luma.com/)、[WayToAGI 日历](https://events.waytoagi.com/)、[点点](https://dots.ai/)、[元宝](https://yuanbao.tencent.com/)、[联谱](https://lianpu.com/) | [fuxiuht/AI-Event-Radar](https://github.com/fuxiuht/AI-Event-Radar)、[RongleCat/awesome-grok-bot](https://github.com/RongleCat/awesome-grok-bot) | 默认覆盖沪杭、旧金山或海外；南京场次少，需要时可扩展城市参数 |
| `malaysia_scrapers` | Eventbrite、Meetup、Luma、Eventsize、Peatix、Instagram、Facebook Page、政府机构网站 | [aiecosystemengineer/ai-eventscraper](https://github.com/aiecosystemengineer/ai-eventscraper)（`config/sources.yaml`） | 坐标锁定吉隆坡（3.1390, 101.6869），改坐标后可用于南京 |
| `static_lists` | 各城市 AI 社区/组织者官方入口 | [hades217/awesome-ai-communities](https://github.com/hades217/awesome-ai-communities)、[gelinruozhi/jinan-ai-events](https://github.com/gelinruozhi/jinan-ai-events)、[AI-Maker-Space/Awesome-AIM-Index](https://github.com/AI-Maker-Space/Awesome-AIM-Index)、[awala/Awesome-Polish-AI](https://github.com/awala/Awesome-Polish-AI)、[kaarelkaarelson/awesome-sf-events](https://github.com/kaarelkaarelson/awesome-sf-events) | 静态人工清单（成都/济南/波兰/旧金山/美国），无南京自动数据源 |

## 企业微信推送配置

`sources.yaml` 中的 `webhook` 使用 `${WECOM_WEBHOOK}` 占位，不提交真实 key。运行 `--push` 前设置环境变量：

```bash
export WECOM_WEBHOOK="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=<your-key>"
python3 main.py --push
```

也可复制 `.env.example` 为 `.env` 本地保存（已加入 `.gitignore`）。未设置时 `--push` 会明确报错，不会发送或写入已推送状态。

## 判定口径

- **免费**：严格执行「页面显示免费才算免费」。`¥0-XXXX`、未标票价、票价待定、暂停售卖、费用未公布均记为 `unverified`，不计入免费；`¥39 押金（签到全退）` 记为 `no`。
- **周末/节假日**：`start_date` 至 `end_date` 区间内任一天为周六/周日，或落在 `sources.yaml` 的 `holidays` 法定假期表内即命中；明确标注「仅工作日场次」的系列（如 1/5–1/29 周二~周五观影）不命中。
- **去重**：先按规范化 URL（去 query/fragment），再按（归一化标题 + 起始日期）判重；实时数据优先于快照，并补齐空字段。
- **推送去重**：已推送活动 ID 保存在 `data/pushed.json`（首次运行自动从 `/workspace/.huodongxing_pushed.json` 迁移）；推送时仅包含新增的「节假日/周末 + 免费」活动，Markdown 控制在 4096 字节以内，失败自动重试一次。

## 产出文件

| 路径 | 内容 |
|---|---|
| `report.html` | 数据源运行状态 + 全部南京活动总表（含链接与来源标注） |
| `data/latest.md` | 企业微信格式 Markdown（周末免费 / 免费但工作日 / 周末收费三节） |
| `data/latest.json` | 全量结构化活动数据与各来源运行状态 |
| `data/pushed.json` | 已推送活动 ID 记录 |
| `data/verified_seed.json` | 已逐条核验的活动种子快照（含活动行、B站会员购、江苏公共文化云、官方补充源） |

## 已知限制与扩展

1. 活动行直连会被 `rush-403` / WAF 拦截，当前以已核实快照兜底；直连恢复后自动切换为实时数据，也可通过外部抓取通道更新 `data/verified_seed.json`。
2. 节假日表目前仅录入 2027 年元旦（1/1–1/3），其余法定假期需在 `sources.yaml` 的 `holidays` 中补充。
3. 本项目聚焦「获取 + 筛选 + 推送」，未内置从南京地铁 2 号线「学则路站」出发的耗时与换乘估算；如需可在 `pipeline.py` 的 `render_markdown` 中增加路线估算环节。
4. 若要将每日定时执行接入自动化调度，命令为 `python3 /workspace/nanjing-activity-hub/main.py --push`。
