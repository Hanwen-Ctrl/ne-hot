---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 56304acd69cca334d4539831e2466e97_45169a8de8ad11f1a20652540072b1e8
    ReservedCode1: c32zimAIzww0D/t/AcyZwsSSNygjIFspla6K1Hn46FnVhmGiDDCIZT0U9OA77H7iZMBXPNZHP1NJJ0gzd7pcgcQP27qy2rtwQh48lE7jTgIL0YatUU5j8AnpS+D+E32blNGp9S02baC/2NtlLAcV5FlyJKmg5GLBuT0Ch+8Es+df8Ve6H0r7gw2FHoM=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 56304acd69cca334d4539831e2466e97_45169a8de8ad11f1a20652540072b1e8
    ReservedCode2: c32zimAIzww0D/t/AcyZwsSSNygjIFspla6K1Hn46FnVhmGiDDCIZT0U9OA77H7iZMBXPNZHP1NJJ0gzd7pcgcQP27qy2rtwQh48lE7jTgIL0YatUU5j8AnpS+D+E32blNGp9S02baC/2NtlLAcV5FlyJKmg5GLBuT0Ch+8Es+df8Ve6H0r7gw2FHoM=
---

# 架构与算法

## 一句话数据流

```
config/sources.json
   ↓ fetch_rss / fetch_html_list   （并发 6，超时 20s，UA 伪装）
原始条目 raw_items                   （标题、摘要、链接、发布时间、信源）
   ↓ fetch_detail_time              （只对缺时间或缺摘要的条目，每源≤30、总≤150）
时间/正文摘要补全 + 摘要相关性校验
   ↓ build_events                   （时间窗过滤 + seen 去重 + 聚簇 + 打分）
事件 events
   ↓ write_report / write_site
reports/*.md + site/index.html
```

## 模块职责（`nehot.py` 单文件）

| 函数 | 职责 |
|---|---|
| `http_get` | 统一请求：UA、gzip、超时、字节上限，失败抛异常由调用方计入 `errors` |
| `fetch_rss` | 解析 RSS/Atom，兼容 `pubDate` / `dc:date` / `updated` 多种时间格式 |
| `fetch_html_list` | 中文站列表页：按选择器规则抽 `<a>` 链接，过滤导航与栏目页 |
| `fetch_detail_time` | 详情页补抓：先取 `<meta description>`（过滤 boilerplate），再围绕标题定位正文首段 |
| `tokenize` / `similarity` | 中文 2-gram、英文分词去停用词，Jaccard 相似度 |
| `entities` / `names_only` | 专名抽取；剔除「新能源/行业/公司」等泛化词与数字单位 |
| `cluster_items` | 事件聚簇（见下） |
| `score_cluster` | 热度打分 + 选主报道（一手信源优先） |
| `build_events` | 时间窗、`seen.json` 首次发现兜底、导购降权 |
| `pick_top` / `mixed_top` | 同源配额 + 国内/海外混排 |
| `write_report` / `write_site` | Markdown 与静态站点渲染 |
| `llm_polish` | 可选 LLM 摘要接口，无 API Key 时静默跳过 |

## 关键设计决策

### 1. 为什么不用大模型做聚簇

成本上，每天 200–1000 条目调 API 不便宜；稳定性上，模型输出的判定不可复现，同一条新闻今天合并、明天不合并，用户会察觉。当前三层规则（标题向量 + 专名 + 逐条比对）在两源真实数据上的误合并率为 0（样本：12 源 48 小时，全量人工校验多源事件）。

代价是召回率偏低——同一事件的不同角度报道（如「十五五储能方案」与「3 亿千瓦目标解读」）可能不合并。这被接受：**热榜的信噪比比覆盖率更重要**。

### 2. 为什么时间未知的条目要降权而不是丢弃

中文站普遍不在列表页给时间。若直接丢弃，国内动态会大面积消失。处理链路是三级兜底：

1. 列表页有 `YYYY-MM-DD` 就用；
2. 没有则按列表倒序位置推断（每格 20 分钟），打 `time_inferred` 标记，权重 ×0.9；
3. 仍无则查 `data/seen.json` 里的首次发现时间，权重 ×0.4，且每源最多 25 条。

`seen.json` 是长期记忆：一条链接第一次被看到的时间被永久记录，所以即使当天没抓到时间，明天再见到时也知道它「至少是昨天以前的」。

### 3. 摘要相关性校验（`summary_relevant`）

中文站列表页的「摘要」经常是站点头条推荐，与标题完全无关。校验规则：标题与摘要的 token 交集占标题 token 的比例 ≥ 0.12 才采信，否则丢弃并回落到「原文未提供摘要，点击标题查看」。

这一步把「今日招中标动态」这类错配摘要的干扰降到了最低。

### 4. 导购内容隔离

Black Friday、Prime Day 一类导购文章标题里带 `deal`、`% off`、`discount`，会污染「资本/市场」分类。处理方式是：这类条目**不参与事件合并**（避免把不同商品的折扣并成一条），且热度 ×0.4，自然沉出要闻区。

## 数据结构

`data/events.json`（每个元素是一个事件）：

```json
{
  "id": "e_20261125_012",
  "title": "目标3亿千瓦：“十五五”新型储能实施方案释放六大信号！",
  "summary": "……",
  "category": "storage",
  "category_name": "储能",
  "region": "cn",
  "heat": 2.0,
  "sources": ["中国储能网", "电池网"],
  "lead": { "source": "中国储能网", "title": "...", "url": "http://...", "published": "..." },
  "items": [ { "source": "...", "url": "...", "title": "...", "summary": "..." } ],
  "published": "2026-11-25T09:10:00+08:00"
}
```

`data/stats.json` 是信源体检表：每个源抓到的条数、最新时间、失败原因。每天跑完先看这张表，就知道哪个源挂了。

## 扩展点

- **新分类**：往 `CATEGORIES` 加一组 `(id, 中文名, 关键词列表)`，报告分区自动多一节。
- **地区权重**：`mixed_top` 里调整国内/海外配比。
- **LLM 摘要**：给 `llm_polish` 填上 endpoint 与 key，要闻会走一次模型润色；不填则用原文摘要。
- **推送**：`run()` 末尾拿到 `events` 后接任意 webhook 即可，不侵入主流程。
*（内容由AI生成，仅供参考）*


## 公众号与人工精选通道

两条不依赖网页抓取的补充通道，都在 `run()` 的抓取阶段合并进 `all_items`，之后完全复用同一套判重、聚簇、打分逻辑，不产生分支逻辑。

| 通道 | 入口 | 生效条件 | 字段补全 |
|---|---|---|---|
| 公众号 RSS 桥 | `config/wechat_sources.json` | 该账号 `enabled=true` 且 `rss` 非空 | `region=cn`、`lang=zh`、`kind=rss`，其余取清单里的 `tier` / `category` |
| 人工精选 | `data/manual.json` 的 `items` | 文件存在且有合法条目（`title` + `url`） | 缺省填 `source=人工精选`、`region=cn`、`tier=T1.5`、`category_hint=general` |

设计取舍：

- **不与 `sources.json` 混写**。公众号的身份是「账号」而不是「一个 feed 地址」，单独一张表才能记录挑号理由（`why` 字段）和待接入状态，也避免和别人分享的 `sources.json` 冲突。
- **`enabled` 与 `rss` 双条件**。单独一个 `enabled` 会在没填地址时静默抓到 0 条，报错指向不明；双条件让"未接入"成为明确状态，启动日志直接打印 `0/20`。
- **人工精选不做时间窗硬过滤之外的额外限制**。手填条目的 `published` 同样参与时效打分，写老文章不会因为"人工"就获得豁免。
