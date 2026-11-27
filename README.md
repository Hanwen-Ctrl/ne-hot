---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 56304acd69cca334d4539831e2466e97_44074e7fe8ad11f1a20652540072b1e8
    ReservedCode1: hJCgtUudCrO1sF2BOyTGS1nGZL0JULXoloukrz+kO+JYusGx15GvnggUG2BibnYclb2ro6SfPWfH2HtLRUcEdB0Jfvp+eSm3WneRmLohBcGZwQRayuKeYVRHfBIW9RNeEf3p0Y/x2Ub/8gXEac5UPeB93tbUxPBI65BQP0QRGzHp3gTtvwAOoBvJArM=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 56304acd69cca334d4539831e2466e97_44074e7fe8ad11f1a20652540072b1e8
    ReservedCode2: hJCgtUudCrO1sF2BOyTGS1nGZL0JULXoloukrz+kO+JYusGx15GvnggUG2BibnYclb2ro6SfPWfH2HtLRUcEdB0Jfvp+eSm3WneRmLohBcGZwQRayuKeYVRHfBIW9RNeEf3p0Y/x2Ub/8gXEac5UPeB93tbUxPBI65BQP0QRGzHp3gTtvwAOoBvJArM=
---

# NE HOT · 新能源行业热点聚合日报

> AI HOT 的新能源版本。每天自动扫一遍国内外新能源信源，把同一件事的多家报道合并成一条事件，按「独立信源数 × 时间衰减 × 信源权重」算热度，产出 Markdown 日报 + 静态站点。

NE = **New Energy**。覆盖光伏、储能、锂电、氢能、风电、电动车、电网、政策、资本、技术十个方向，国内外混合排序，不依赖任何大模型 API（可选启用）。

## 为什么做这个

新能源行业的信息有三个特点：

1. **碎片化** —— 政策在政府网站、装机数据在协会、技术进展在论文预印本、海外项目在英文垂媒，没有一站式入口。
2. **同质化** —— 一件事会被十几家媒体改写转载，信息流里 80% 是重复内容。
3. **时效性强** —— 招中标、电价政策、季度出货量，错过一周就失去价值。

NE HOT 的做法是：**只信"几家独立信源同时说了"这件事**。一条消息如果只有单一来源，它排在后面；如果 PV Tech、Energy-Storage.News、中国储能网都在报，它自动进今日要闻。

## 特性

- **零依赖**：纯 Python 标准库（urllib + xml.etree + re），`Python >= 3.9` 直接跑，不需要 pip install。
- **国内外双轨**：12 个信源（8 个英文垂媒 + 4 个中文行业站），要闻区按国内/海外混合配比，避免英文源淹没中文动态。
- **事件级聚合**：不是简单罗列文章，而是把同一事件的多个报道合并成一条，标注「N 源」，并给出一手信源作为主报道。
- **热度可解释**：热度分由公式算出，不是黑盒排序，参数全部写在源码里可调。
- **双产物**：`reports/YYYY-MM-DD.md`（可发公众号/群）+ `site/index.html`（可直接 GitHub Pages 托管）。
- **可断点**：`data/seen.json` 记录每条链接首次出现时间，抓不到发布时间的中文站用首次发现时间兜底并降权。
- **易扩展**：加一个信源 = 往 `config/sources.json` 里加一段 JSON，无需改代码。

## 快速开始

```bash
git clone <your-repo> ne-hot && cd ne-hot
python nehot.py                      # 默认 48 小时窗、10 条要闻
python nehot.py --hours 24 --top 15  # 只看过去 24 小时，要闻 15 条
python nehot.py --no-detail          # 跳过详情页补抓（更快，但中文站时间会缺失）
python nehot.py --offline            # 用上次抓取的数据重新生成报告（改模板时用）
```

产物位置：

```
reports/2026-11-25.md   # 日报正文
site/index.html         # 静态站点（双击即可看）
data/events.json        # 结构化事件数据，供二次开发
data/raw.json           # 原始条目快照
data/stats.json         # 信源体检结果
```

## 目录结构

```
ne-hot/
├── nehot.py                  # 主程序（抓取 / 聚簇 / 打分 / 出报告 / 出站点）
├── config/sources.json       # 网页信源配置（含 tier、地区、抓取方式、实测状态）
├── config/wechat_sources.json # 公众号清单（20 个候选，填 RSS 即生效）
├── docs/ARCHITECTURE.md      # 架构与算法细节
├── docs/WECHAT.md            # 公众号接入指南（wechat2rss / RSSHub / 人工精选）
├── reports/                  # 每日 Markdown 日报
├── site/index.html           # 静态站点
├── data/                     # 抓取快照、事件库、去重状态、manual.json（人工精选）
└── .github/workflows/daily.yml  # 每日自动构建并提交
```

## 信源体系

信源按可信度分三层，权重直接进热度公式：

| Tier | 含义 | 权重 | 本仓库示例 |
|---|---|---|---|
| T1 | 官方一手（企业官网、政府、协会） | 2.0 | 预留（接入需处理反爬与格式） |
| T1.5 | 准官方 / 垂类权威 | 1.5 | IEEE Spectrum · Energy |
| T2 | 行业媒体 | 1.0 | Electrek、PV Tech、Canary Media、Utility Dive、InsideEVs、Energy-Storage.News、索比光伏网、中国储能网、电池网、索比氢能网 |

当前启用 12 个源（`status=ok`，2026-11-25 本机实测）：

| 地区 | 信源 | 抓取方式 | 主覆盖 |
|---|---|---|---|
| 海外 | Electrek | RSS | 电动车 / 充电 |
| 海外 | InsideEVs | RSS | 电动车 |
| 海外 | Energy-Storage.News | RSS | 储能项目 |
| 海外 | PV Tech | RSS | 光伏制造 / 电站 |
| 海外 | Canary Media | RSS | 美国能源转型 |
| 海外 | Utility Dive | RSS | 电网 / 公用事业 |
| 海外 | IEEE Spectrum · Energy | RSS | 电力电子 / 前沿技术 |
| 海外 | Offshore Energy | RSS | 海上风电 / 海工（偶发 429） |
| 国内 | 索比光伏网 | HTML 列表解析 | 光伏政策 / 招中标 |
| 国内 | 中国储能网 | HTML 列表解析 | 储能政策 / 项目 |
| 国内 | 电池网 | HTML 列表解析 | 锂电 / 出货量 |
| 国内 | 索比氢能网 | HTML 列表解析 | 氢能 |

### 加一个新信源

编辑 `config/sources.json`，往 `sources` 数组追加：

```json
{
  "id": "my-source",
  "name": "某某新能源",
  "region": "cn",           // cn | global
  "lang": "zh",             // zh | en
  "kind": "rss",            // rss | html
  "url": "https://example.com/feed/",
  "tier": "T2",
  "category": "storage",
  "enabled": true
}
```

`kind=rss` 走标准 RSS/Atom 解析；`kind=html` 走列表页链接抽取（适配中文站无 RSS 的情况）。加完跑一次 `python nehot.py --hours 48`，`data/stats.json` 会给出该源抓到的条数，抓不到就把 `enabled` 改回 `false`。

### 公众号接入

已挑好 **20 个公众号**，写在 [`config/wechat_sources.json`](config/wechat_sources.json)，默认全部 `enabled: false`，只等填 RSS 地址。完整接法见 [`docs/WECHAT.md`](docs/WECHAT.md)，一分钟版本：

1. 自建 [wechat2rss](https://github.com/ttttmr/Wechat2RSS) 或 RSSHub 微信路由，把公众号转成 feed；
2. 把 feed 地址填进该账号的 `rss` 字段，`enabled` 改 `true`；
3. 直接跑 `nehot.py`，启动日志会打印 `公众号 N/20 个已通过 RSS 桥接入`，不必再动 `sources.json`。

**为什么不直连微信**：直连需要维持登录态、易触发风控，放进开源仓库等于让每个使用者拿自己账号去试风险。桥接服务自己跑，NE HOT 只消费 RSS，职责分开。

**不想搭桥也行**：手填 `data/manual.json` 的 `items`（字段和内部条目一致），每周挑 3–5 篇公众号好文贴进去，会正常参与合并与排序。人挑的内容天然比算法更懂什么重要。

| 分组 | 已选公众号 |
|---|---|
| 政策 / 官方 | 国家能源局、国家发展改革委、中国能源报、中国电力报 |
| 储能 | 北极星储能网、储能与电力市场、阳光电源 |
| 电池 | 高工锂电、电池中国、宁德时代 |
| 光伏 / 风电 | 索比光伏网、光伏們、风电头条 |
| 氢能 | 氢云链、势银能链 |
| 电网 / 综合 | 北极星电力网、能见Eknower、华夏能源网 |
| 电动车 | 电动汽车观察家、第一电动汽车网 |

选号只有三条标准：**一手性**（政策/数据/项目原文优先）、**垂直度**（每个细分赛道至少一个主力号）、**低噪音**（营销号、纯转载号不接）。

## 热度算法

```python
heat = Σ( 信源权重 × 时间衰减 × 时间可信度 )        # 同事件的所有报道累加
```

| 因子 | 取值 |
|---|---|
| 信源权重 | T1=2.0 / T1.5=1.5 / T2=1.0 |
| 时间衰减 | ≤24h=1.0，24–48h=0.5，>48h=0.3，时间未知=0.4 |
| 时间可信度 | 时间由列表页顺序推断 ×0.9 |
| 导购降权 | 促销/折扣类内容 ×0.4，且不参与事件合并 |

排序之外还有两条规则保证版面可读：

- **同源配额**：单一信源在要闻区最多占 2 条，防止某站刷屏；
- **国内/海外混合**：要闻区强制混排，国内动态占比不低于 1/3。

## 事件合并怎么做

不使用大模型，靠三层信号（详见 `docs/ARCHITECTURE.md`）：

1. **标题向量**：中文按 2-gram、英文按词切分，去掉停用词后算 Jaccard 相似度，≥0.34 判为同一事件；
2. **专名实体**：提取公司/机构/车型/型号专名，共享 ≥2 个且相似度 ≥0.18 时合并（数字+单位如 30GW 不参与，太容易撞）；
3. **逐条比对**：新条目只与簇内每条已有报道比对，不与并集比对，避免 A≈B、B≈C 导致 A 与 C 被链式误合。

准确率优先于召回率：宁可让同一事件的两次报道各占一条，也不把两件不同的事并成一条。

## 内容清洗（避免"看起来热闹、其实没用"）

聚合类项目最容易翻车的地方不是抓不到，而是抓到一堆噪音。目前内置三道清洗：

| 清洗项 | 规则 | 目的 |
|---|---|---|
| 摘要相关性校验 | 列表页摘要与标题做 2-gram 比对（先剔除"储能/光伏/项目/中国"等行业通用词），命中率不足 15% 直接丢弃摘要 | 中文站列表页摘要常挂站点头条，会张冠李戴 |
| 软文降权 | 试驾/评测/攻略/榜单/How-to 类标题 ×0.5 | 消费类内容不占要闻版面 |
| 促销过滤 | 折扣、"X% off"、"限时"等 ×0.4，且不参与事件合并 | 同上 |

抓取侧对 `429 Too Many Requests` 做一次 4 秒退避重试；仍失败的信源会在终端和 `data/stats.json` 里标黄，不影响整轮构建。缺摘要的条目统一输出"原文未提供摘要，点击标题查看 XX 原文"，不做任何编造。

## 输出示例

```markdown
## 今日要闻

**1. 目标3亿千瓦："十五五"新型储能实施方案释放六大信号！**　`热度 2.0`　`2 源`　`储能`

新型储能装机目标上调至 3 亿千瓦，方案明确容量电价、调用机制等六大配套信号……

- 主报道：[中国储能网 · 11-25 09:10](...)
- 其他信源：[电池网](...)
```

完整样例见 `reports/2026-11-25.md`，站点版见 `site/index.html`。

## 自动部署

`.github/workflows/daily.yml` 已配好：每天 UTC 00:00（北京时间 08:00）自动抓取、生成、提交。整条链路只靠 `git push`，不需要任何密钥。

想发到自己的站点，打开仓库 Settings → Pages，Source 选 `main` 分支 `/site` 目录即可。

## Roadmap

- [ ] 公众号 RSS 桥接（wechat2rss / RSSHub）内置适配
- [ ] 官方一手源：国家能源局、能源局各省监管办、中关村储能产业技术联盟（CNESA）、BNEF 摘要
- [ ] 招中标数据表抽取（价格、容量、业主），做「储能 EPC 单价走势」小图表
- [ ] 事件维度的跨日追踪（同一事件的后续进展自动挂在事件时间线上）
- [ ] 可选 LLM 摘要：`llm_polish()` 已留接口，未配置 API 时自动跳过
- [ ] Telegram / 飞书 / 企业微信机器人推送

## 免责声明

本项目仅做公开信息的聚合与索引，不存储、不复刻原文。所有内容的著作权归原媒体与作者所有，点击标题跳转原文。抓取频率默认为每日一次，请勿调高频率对目标站点造成压力。

## License

MIT
*（内容由AI生成，仅供参考）*
