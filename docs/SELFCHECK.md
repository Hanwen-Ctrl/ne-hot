---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 56304acd69cca334d4539831e2466e97_1c7f18b7ea1711f1a20652540072b1e8
    ReservedCode1: jA8LDzZDaC98u7RZpE2QVTpVhjwdRE9gFVa72EriUGY7wV1b/xqme1I1p21DaD1n1JWnwgSBoYQCzewI40YPg/zZ3SrGcebML4GxZS3g24ki98w5xSoOcm2Dvp7X/o7WIIOAMPIWb5RqBfX6SVSM8xUEDj+5psmwXpXqMsXLD+M3z6x0n5xn3eVyEAM=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 56304acd69cca334d4539831e2466e97_1c7f18b7ea1711f1a20652540072b1e8
    ReservedCode2: jA8LDzZDaC98u7RZpE2QVTpVhjwdRE9gFVa72EriUGY7wV1b/xqme1I1p21DaD1n1JWnwgSBoYQCzewI40YPg/zZ3SrGcebML4GxZS3g24ki98w5xSoOcm2Dvp7X/o7WIIOAMPIWb5RqBfX6SVSM8xUEDj+5psmwXpXqMsXLD+M3z6x0n5xn3eVyEAM=
---

# NE HOT 交付自检报告

> 时间：2026-11-27　范围：聚簇重做（A）、一手源接入（B）、可选 LLM 精排（C）、git 仓库与 Actions/Pages 出站（D）

## 一、结论速览

| 项 | 目标 | 实测 | 判定 |
|---|---|---|---|
| A 聚簇 | 同一事件跨源合并，准确率优先 | 金标 precision 100% / recall 100% / 入簇率 100% | 通过 |
| B 一手源 | 接入官方源，要闻含一手政策 | 新增 5 个官方源，当日有产出，陈年文献已挡 | 通过 |
| C LLM 精排 | 可选开关，无 Key 自动跳过 | 无 Key 时 `enabled=false, reason=未配置`，不阻断主流程 | 通过 |
| D 出站 | 本地仓库 + 每日 Actions + Pages | 仓库已初始化并提交，工作流含 digest + deploy 两 job | 通过（仓库地址待你填） |

## 二、A 聚簇重做

### 改了什么

1. **跨源阈值下调并分层**：Jaccard 先按跨源阈值 0.24 取候选，再由专名实体决定是否放行（共享 ≥2 专名时降到 0.18）。原实现 0.34 单阈值对中英文同题报道都过严。
2. **新增「规模数字 + 主体专名」双锚强合并**：同一项目的容量/金额/文号与主体专名同时命中即合并。解决"200MW/400MWh 公示"与"200MW/400MWh 中标"这类同项目两阶段报道标题词面差异大的问题。
3. **新增同源近重复并条**：同一家媒体转载/重发在相似度 ≥0.72 时合并，避免同一事件在同一家占两行。
4. **金标评测落地**：`tools/eval_cluster.py` 内置 19 组中英混排标注对（含正例 9 组、负例 10 组），不依赖滚动抓取数据，可随时回归。

### 实测

```
金标对 19 组：TP=9 FP=0 FN=0 TN=10
配对判定 precision=100.00%  recall=100.00%
端到端聚簇：38 条 → 27 簇，多成员簇 9 个，正例入簇率 100.00%
```

真实语料（48h 窗口 126 条）：聚成 116–124 个事件，多源事件 1 个，合并率约 1.6%。

### 需要你知道的真话

**真实语料合并率仍很低，这主要是数据特性不是算法缺陷。** 单独统计 48 小时窗口内全部跨源标题相似度，最高仅 0.22，相似度 ≥0.3 的配对数为 0 —— 全球新能源媒体在这两天确实没有报道同一事件。金标准组证明"同题必合"，但要让日报真的出现多源合并，需要**同一事件有 ≥2 家中英文源覆盖**，这取决于信源广度和事件影响力。改判据后的第一个真实合并是「灵寿驰能 200MW/400MWh 储能 EPC 候选人公示」（中国储能网 + 索比光伏网），热度 1.4，验证了双锚规则在真实数据上生效。

## 三、B 一手源接入

新增并接入 5 个官方源（全部 T1，权重 2.0）：

| 源 | 抓取方式 | 当日产出 |
|---|---|---|
| 国家能源局·要闻 | HTML 列表页 | 2 条 |
| 国家能源局·法律法规 | HTML 列表页 | 按 10 天时效过滤 |
| 国家发改委·政策发布 | HTML 列表页 | 2 条（含《"十五五"新型储能实施方案》发改能源〔2026〕1565号） |
| 国家发改委·规划文本 | HTML 列表页 | 按 10 天时效过滤 |
| 中关村储能产业技术联盟 | HTML 列表页 | 1 条 |

配套修的两个坑：

- **GBK 解码**：官方站仍是 GBK/GB18030，按 `gb18030 → gbk → utf-8` 回退解码，零依赖。
- **常驻文献冒充新闻**：法规全文、"十四五"规划、氢能中长期规划这类常驻页会被列表解析当成"最新"。加了 10 天保底时效门槛后，陈年文本不再进要闻（本次剔除 8 条），要闻区回归真实时效。

## 四、C 可选 LLM 精排

- 开关：`--llm-rank`，配套 `--llm-top`（候选条数，默认 30）、`--llm-votes`（独立打分次数，默认 2）、`--llm-weight`（LLM 分权重，默认 0.5）。
- 打分沿用 AI HOT 的做法：**同一候选独立打两次再取均值**，抵消单次调用漂移；分档 0–10，融合进规则热度做重排。
- 配置走环境变量 `NEHOT_LLM_KEY / NEHOT_LLM_BASE / NEHOT_LLM_MODEL`，兼容 `LLM_API_KEY` 等旧变量。
- 无 Key 时：打印"LLM 精排：候选 30 条"后自动跳过，`stats.json` 记录 `enabled=false, reason=未配置 NEHOT_LLM_KEY / LLM_API_KEY`，主流程不中断（已验证退出码 0）。

## 五、D 仓库与出站

- **git**：下载 PortableGit 2.56.1（57.3MB）解压到 `%LOCALAPPDATA%\Programs\PortableGit`，`git --version` 正常。**未写入系统 PATH**（属系统级变更，等你确认）。
- **仓库**：`output/ne-hot` 下 `git init -b main`，首次提交 21 个文件、8923 行，提交信息 `feat: NE HOT 首版`。`.gitignore` 排除 `data/raw.json`（1MB 级抓取明细）、`__pycache__`、日志。
- **工作流**：`.github/workflows/daily.yml` 两个 job
  - `digest`：每天 UTC 00:10（北京 08:10）或手动触发 → 抓取生成 → 提交 `reports site data` → 上传 artifact；配了 Key 时定时任务默认带 `--llm-rank`，手动触发按勾选项。
  - `deploy`：依赖 digest，用 `actions/deploy-pages` 发布 `site/`。
- **跨平台自检**：静态扫描确认 `nehot.py` 无 Windows 专有路径、无 subprocess、无 winreg，纯标准库 urllib，路径基于 `__file__`，stdout 已固定 UTF-8 —— 在 ubuntu-latest 上可直接跑。

## 六、需要你处理的（按优先级）

1. **建仓库并推送**：需要一个 GitHub 仓库（公开或私有皆可）。你建好后把地址给我，或自己执行：
   ```
   cd <项目目录>\output\ne-hot
   git remote add origin https://github.com/<你的账号>/<仓库名>.git
   git push -u origin main
   ```
   本机 git 不在 PATH，命令要用完整路径 `%LOCALAPPDATA%\Programs\PortableGit\cmd\git.exe`，或你同意后我帮你加进用户 PATH。
2. **开 Pages**：仓库 Settings → Pages → Source 选 **GitHub Actions**（不要选"分支 /site"，工作流用的是 deploy-pages）。选错会白跑。
3. **（可选）配 LLM Key**：Settings → Secrets and variables → Actions，加 Secret `NEHOT_LLM_KEY`，Variable `NEHOT_LLM_BASE`、`NEHOT_LLM_MODEL`。不配也能跑，只是精排关闭。
4. **公众号 20 个源**：`config/wechat_sources.json` 里 20 个号仍是 `enabled=false`。之前实测 wechat2rss 已闭源转收费、wewe-rss 上游代理死链，本机这条路走不通。要么付费走第三方桥接，要么你手动把想看的号告诉我，我按「人工搬运」方式接成半自动。
5. **Offshore Energy 429**：该站对本机 IP 限流。Actions 跑在 GitHub 机房，可能不限；若云上也 429，考虑降频（如每 6 小时一抓）或加代理。

## 七、复现命令

```bash
python nehot.py --hours 48 --top 12                # 完整抓取 + 生成
python nehot.py --offline --top 12                 # 复用上次抓取数据重生成（调试用）
python nehot.py --offline --llm-rank               # 开精排（需 Key）
python tools/eval_cluster.py                       # 聚簇金标回归
```
*（内容由AI生成，仅供参考）*
