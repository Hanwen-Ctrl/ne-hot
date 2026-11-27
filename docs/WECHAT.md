---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 56304acd69cca334d4539831e2466e97_af6980c9e95011f1a20652540072b1e8
    ReservedCode1: SKy/3kWeROypGwT7UIyPRV9K/W19rC5bpHyfgTfyL4qqUUN4LtomwMc8PQq8U/h+qzIndMtDcU3jyb/sQYVhQG13eVggNvY97i0ZGH2Va6Lr2ao+u2Yfi1ZbnjRrjiuRS/hNOx4b7I97RID1plXMCjjHQf7IAprMgCKfDSQSkLn+4bcdSobCzgPttz8=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 56304acd69cca334d4539831e2466e97_af6980c9e95011f1a20652540072b1e8
    ReservedCode2: SKy/3kWeROypGwT7UIyPRV9K/W19rC5bpHyfgTfyL4qqUUN4LtomwMc8PQq8U/h+qzIndMtDcU3jyb/sQYVhQG13eVggNvY97i0ZGH2Va6Lr2ao+u2Yfi1ZbnjRrjiuRS/hNOx4b7I97RID1plXMCjjHQf7IAprMgCKfDSQSkLn+4bcdSobCzgPttz8=
---

# 公众号接入指南

NE HOT **不直连微信**。原因很直接：抓公众号正文需要维持登录态且容易被风控，把这种代码放进开源仓库，等于让每个使用者拿自己的账号去试风险。更合适的做法是把公众号转成 RSS，本项目只消费 RSS，两边职责分开。

清单在 [`config/wechat_sources.json`](../config/wechat_sources.json)，共 20 个候选，按「政策 / 储能 / 电池 / 光伏 / 风电 / 氢能 / 电动车 / 电网 / 综合」分组，每条都写了为什么值得接。

## 状态

| 项 | 说明 |
|---|---|
| 候选账号 | 20 个，全部 `enabled: false`、`rss: ""` |
| 生效条件 | `enabled: true` **且** `rss` 已填 |
| 生效后的行为 | 自动并入信源列表，`region=cn`、`lang=zh`、权重取 `tier` 字段，无需改 `sources.json` |
| 未接时的行为 | 启动时打印 `公众号 0/20 个已接入`，不影响主流程 |

## 方案 A：wechat2rss（推荐，自建）

[wechat2rss](https://github.com/ttttmr/Wechat2RSS) 是现成的开源桥，Docker 一条命令起服务：

```bash
docker run -d --name wechat2rss -p 8080:8080 \
  -v $(pwd)/config.yaml:/app/config.yaml \
  ttttmr/wechat2rss:latest
```

起好之后，按它 README 说明把目标公众号的文章链接喂进去，会生成一个形如 `http://<你的地址>/feed/xxxx.xml` 的订阅地址。把这个地址填进配置：

```json
{
  "name": "储能与电力市场",
  "tier": "T1.5",
  "category": "storage",
  "region": "cn",
  "enabled": true,
  "rss": "http://127.0.0.1:8080/feed/xxxx.xml"
}
```

**注意**：桥接服务要长期可访问。GitHub Actions 跑在云端，`127.0.0.1` 它访问不到——云端构建要么把桥部署到公网（加鉴权），要么在本地/自己的服务器上用 cron 跑 `nehot.py`。这两种部署方式在 README 的「自动部署」里都有写。

## 方案 B：RSSHub

RSSHub 的微信路由需要自建并配置公众号凭据，灵活度不如 wechat2rss，胜在和其它信息源统一管理。适合已经在跑 RSSHub 的人：

```
rss: "http://<rsshub地址>/wechat/ce/<公众号相关参数>"
```

具体路由参数以 RSSHub 官方文档为准（微信路由变动较频繁，不在此处固化写法）。

## 方案 C：人工精选（零成本兜底）

不想折腾桥接，又想把公众号内容纳入日报，可以每周手工挑 3–5 篇觉得最有价值的，把链接贴进 `data/manual.json` 的 `items` 数组，字段与内部条目一致：

```json
{
  "items": [
    {
      "title": "标题",
      "url": "https://mp.weixin.qq.com/s/xxxx",
      "summary": "一两句话摘要",
      "published": "2026-11-26T08:00:00+08:00",
      "source": "公众号名称",
      "region": "cn",
      "tier": "T1.5",
      "category_hint": "storage",
      "lang": "zh"
    }
  ]
}
```

这条路的价值在于：**人挑出来的内容天然比算法更懂什么重要**，适合作为热点判断的校准基准。

## 挑号逻辑

选号的标准只有三条，宁少勿滥：

1. **一手性**：一手发政策/数据/项目的优先（国家能源局、发改委、中国能源报），转述型媒体靠后；
2. **垂直度**：一个细分赛道至少一个主力号（储能→北极星储能网 + 储能与电力市场；氢能→氢云链；光伏→索比 + 光伏們；风电→风电头条；电池→高工锂电）；
3. **低噪音**：营销号、通稿号、纯转载号不接。企业官方号只留技术/订单信息密度高的（阳光电源、宁德时代），并且权重压在 T2。

按这个标准，20 个号覆盖了国内新能源的主要信息面；再多就要靠清洗规则压噪音了。
*（内容由AI生成，仅供参考）*
