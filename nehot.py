#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NE HOT —— 新能源领域热点聚合引擎（AI HOT 模式的轻量本地复刻）

处理链路与 AIHOT 保持一致：
    抓取 -> 判重 -> 分类 -> 聚簇(同一事件合并) -> 按事件算热度 -> 出日报

与 AIHOT 的差异（刻意简化）：
    - 不需要 Docker / PostgreSQL / Node，纯 Python 标准库，零第三方依赖
    - 无 LLM 时用规则做分类、摘要与聚簇；配置了 LLM_API_KEY 后自动升级为模型写作
    - 信源配置在 sources.json，与 AIHOT 的 industry/sources.json 同构，可双向迁移

用法：
    python nehot.py                        # 抓取 + 生成今日日报
    python nehot.py --hours 24 --top 15    # 只看 24 小时、要闻取 15 条
    python nehot.py --no-detail            # 跳过详情页补时间，速度快但可能缺发布时间
    python nehot.py --offline              # 不联网，用上次抓取的数据重生成报告
"""

import argparse
import concurrent.futures
import hashlib
import html as htmllib
import json
import math
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urljoin
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(ROOT, "config")
DATA_DIR = os.path.join(ROOT, "data")
REPORT_DIR = os.path.join(ROOT, "reports")
SITE_DIR = os.path.join(ROOT, "site")


def sources_path():
    """信源配置：优先 config/sources.json，兼容根目录旧布局。"""
    for p in (os.path.join(CONFIG_DIR, "sources.json"), os.path.join(ROOT, "sources.json")):
        if os.path.exists(p):
            return p
    return os.path.join(CONFIG_DIR, "sources.json")
TZ_CN = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# ---------------------------------------------------------------- 分类词典
CATEGORIES = [
    ("pv", "光伏", ["光伏", "组件", "硅料", "硅片", "电池片", "逆变器", "perovskite", "钙钛矿",
                    "topcon", "hjt", "perc", "solar", "photovoltaic", "module", "wafer", "pv "]),
    ("storage", "储能", ["储能", "液流", "钠电", "bess", "energy storage", "调频", "容量电价",
                         "共享储能", "独立储能", "长时储能", "飞轮", "supercapacitor"]),
    ("battery", "锂电", ["锂电", "动力电池", "正极", "负极", "隔膜", "电解液", "固态电池",
                         "锂矿", "碳酸锂", "lithium", "cathode", "anode", "electrolyte",
                         "solid-state", "lifepo", "lfp", "ncm"]),
    ("hydrogen", "氢能", ["氢", "电解槽", "绿氢", "燃料电池", "hydrogen", "electrolyzer",
                          "electrolys", "fuel cell", "ammonia", "氨"]),
    ("wind", "风电", ["风电", "海上风电", "风机", "叶片", "塔筒", "wind", "turbine",
                      "offshore wind", "floating wind"]),
    ("ev", "电动车", ["电动车", "新能源汽车", "充电桩", "快充", "换电", "超充", "electric vehicle",
                      "ev ", "charging", "tesla", "byd", "lucid", "rivian", "supercharger"]),
    ("grid", "电网", ["电网", "特高压", "输配电", "电力市场", "现货市场", "虚拟电厂", "grid",
                      "transmission", "utility", "interconnection", "microgrid", "微电网"]),
    ("policy", "政策", ["政策", "发改委", "能源局", "补贴", "规划", "征求意见", "标准",
                        "policy", "regulation", "subsidy", "tariff", "ira ", "fit "]),
    ("finance", "资本", ["融资", "上市", "并购", "定增", "ipo", "财报", "营收", "订单", "中标",
                         "funding", "acquisition", "investment", "raises", "revenue", "deal"]),
    ("tech", "技术", ["研究", "突破", "实验室", "效率纪录", "论文", "中试", "research",
                      "breakthrough", "efficiency record", "lab", "study"]),
]

SOURCE_WEIGHT = {"T1": 2.0, "T1.5": 1.5, "T2": 1.0}

# 低频源保底补入的时效上限（天）：法规全文、多年期规划这类常驻文献
# 一旦进入列表页就会被当成"最新"，必须挡在要闻之外。
FLOOR_MAX_AGE_DAYS = 10
STOP_WORDS = set("the a an of to in for and on with by at from is are was were will be "
                 "new news says said report reports update".split())


def now_utc():
    return datetime.now(timezone.utc)


def http_get(url, timeout=20, max_bytes=900_000):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read(max_bytes)
                charset = resp.headers.get_content_charset()
            break
        except urllib.error.HTTPError as e:
            # 429 是被动限流，退避一次再试；其它错误直接抛出由调用方记录
            if e.code == 429 and attempt == 0:
                time.sleep(4)
                continue
            raise
    if not charset:
        head = raw[:2048].decode("ascii", "ignore").lower()
        m = re.search(r'charset=["\']?([\w-]+)', head)
        charset = m.group(1) if m else "utf-8"
    try:
        text = raw.decode(charset, "ignore")
    except LookupError:
        text = raw.decode("utf-8", "ignore")
    # 不少国内站点 header 写着 utf-8，实际是 GBK，用乱码率判断并回退
    if text.count("\ufffd") > 5 or len(re.findall(r"[锟斤拷涓鍌]", text)) > 8:
        for enc in ("gb18030", "gbk"):
            alt = raw.decode(enc, "ignore")
            if alt.count("\ufffd") < text.count("\ufffd"):
                text = alt
                break
    return text


def parse_date(text):
    """把各种日期写法解析为 UTC datetime，失败返回 None。"""
    if not text:
        return None
    text = text.strip()
    try:
        dt = parsedate_to_datetime(text)
        if dt:
            return dt.astimezone(timezone.utc)
    except Exception:
        pass
    patterns = [
        (r"(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{2})(?::(\d{2}))?", "%Y-%m-%d %H:%M:%S"),
        (r"(\d{4})-(\d{1,2})-(\d{1,2})", "%Y-%m-%d"),
        (r"(\d{4})/(\d{1,2})/(\d{1,2})", "%Y/%m/%d"),
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日", "%Y年%m月%d日"),
    ]
    for pat, _ in patterns:
        m = re.search(pat, text)
        if not m:
            continue
        g = [int(x) if x else 0 for x in m.groups()] + [0, 0, 0]
        try:
            dt = datetime(g[0], g[1], g[2], g[3], g[4], g[5], tzinfo=TZ_CN)
            if 2000 <= dt.year <= now_utc().year + 1:
                return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def load_dt(v):
    """回放 raw.json 时还原时间：优先 ISO（save_json 用 default=str 落盘），再退回通用解析。"""
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(str(v))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return parse_date(v)


def clean_text(s, limit=400):
    if not s:
        return ""
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s)
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmllib.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^[●○◆◇■□·•▪\-\s\|【\[、]+", "", s)
    s = re.sub(r"\s*(?:-\s*)?(?:索比光伏网|索比氢能网|中国储能网|电池网|国际能源网)\s*$", "", s)
    return s[:limit]


# ---------------------------------------------------------------- 抓取
def fetch_rss(src, errors):
    url = src["url"]
    try:
        raw = http_get(url)
    except Exception as e:
        errors.append((src["name"], f"抓取失败：{e}"))
        return []
    body = raw[raw.find("<"):]
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        try:
            root = ET.fromstring(re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+);)", "&amp;", body))
        except Exception as e:
            errors.append((src["name"], f"解析失败：{e}"))
            return []
    items = []
    nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    for node in nodes:
        def get(*tags):
            for t in tags:
                for child in node:
                    tag = child.tag.split("}")[-1]
                    if tag == t:
                        if tag == "link" and child.get("href"):
                            return child.get("href")
                        return (child.text or "").strip()
            return ""
        title = clean_text(get("title"), 200)
        link = get("link", "guid")
        if not link.startswith("http"):
            m = re.search(r'<link[^>]*href="([^"]+)"', ET.tostring(node, encoding="unicode"))
            link = m.group(1) if m else link
        if not title or not link.startswith("http"):
            continue
        published = parse_date(get("pubDate", "published", "updated", "date"))
        summary = clean_text(get("description", "summary", "content", "encoded"), 600)
        items.append({
            "title": title, "url": link.strip(), "published": published,
            "summary": summary, "source_id": src["id"], "source": src["name"],
            "tier": src.get("tier", "T2"), "category_hint": src.get("category", "general"),
            "region": src.get("region", "global"), "lang": src.get("lang", "zh"),
        })
    return items


def fetch_html_list(src, errors):
    """列表页抓取：首页→详情页 URL 绝对化 + 白名单过滤 + 从 URL/标题取发布时间。

    官方站点的列表页结构差异大，只依赖 link_pattern 与 date_in_url 两条正则来适配，
    新增信源不必改代码（见 config/sources.json 的 html 源写法）。
    """
    try:
        raw = http_get(src["url"])
    except Exception as e:
        errors.append((src["name"], f"抓取失败：{e}"))
        return []
    if src.get("row_block"):
        return fetch_html_rows(src, raw, errors)
    pattern = re.compile(src.get("link_pattern", r"https?://[^\s\"']+"))
    noise = src.get("noise_words", [])
    include = src.get("include_words", [])
    keep = src.get("keep_words", [])
    seen, items = set(), []
    for href, text in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', raw, flags=re.S):
        title = clean_text(text, 200)
        if len(title) < 10 or len(title) > 120:
            continue
        if any(w in title for w in noise):
            continue
        if keep and not any(w in title for w in keep):
            continue  # 综合政策栏目里只留能源相关条目
        href = urljoin(src.get("base_url") or src["url"], href.split("#")[0])
        if not pattern.search(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        published = None
        diu = src.get("date_in_url") or []
        if isinstance(diu, str):
            diu = [diu]  # 单条也可写成字符串，避免被逐字符迭代踩到反斜杠
        for pat in diu:
            m = re.search(pat, href)
            if m:
                try:
                    published = parse_date(f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d} 12:00")
                except Exception:
                    published = None
                if published:
                    break
        if not published:
            m = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", title)
            if m:
                published = parse_date(f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d} 12:00")
        items.append({"title": title, "url": href, "published": published, "summary": "",
                      "source_id": src["id"], "source": src["name"], "tier": src.get("tier", "T2"),
                      "category_hint": src.get("category", "general"),
                      "region": src.get("region", "global"), "lang": src.get("lang", "zh"),
                      "infer_order": bool(src.get("infer_order")), "list_index": len(items)})
    return items[:60]


DETAIL_PATTERNS = [
    r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|pubdate|publishdate|og:release_date|weibo:article:create_at|date)["\'][^>]+content=["\']([^"\']+)',
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:article:published_time|pubdate|publishdate)["\']',
    r'(?:发布时间|时间|日期|Published)[^\d]{0,8}(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?(?:\s*\d{1,2}:\d{2})?)',
    r'(1[6-9]\d{9})',
]


def fetch_html_rows(src, raw, errors):
    """行区块解析：适用于把标题/日期/摘要放在同一个 <a> 或 <li> 块里的站点。

    这类站点 URL 里没有日期，但区块内有"2026-11-14 00:00"这样的文本，
    按块解析可同时拿到标题、日期与摘要，比 infer_order 猜测可靠。
    """
    pattern = re.compile(src.get("link_pattern", r"/"))
    noise = src.get("noise_words", [])
    keep = src.get("keep_words", [])
    seen, items = set(), []
    for block in re.findall(src["row_block"], raw, flags=re.S):
        m = re.search(r'<a[^>]+href="([^"]+)"', block)
        if not m:
            continue
        href = urljoin(src.get("base_url") or src["url"], m.group(1).split("#")[0])
        if not pattern.search(href) or href in seen:
            continue
        attr = re.search(r'<a[^>]+title="([^"]{6,120})"', block)
        texts = [clean_text(t, 300) for t in re.findall(r">([^<]{8,300})<", block)]
        texts = [t for t in texts if t]
        title = clean_text(attr.group(1), 200) if attr else (texts[0] if texts else "")
        if not (10 <= len(title) <= 120):
            continue
        if any(w in title for w in noise):
            continue
        if keep and not any(w in title for w in keep):
            continue
        published = None
        dm = re.search(r"(20\d{2})-(\d{1,2})-(\d{1,2})", block)
        if dm:
            published = parse_date(f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d} 12:00")
        summary = ""
        for t in texts:
            if t == title or re.match(r"^20\d{2}-\d{1,2}-\d{1,2}", t):
                continue
            if len(t) > len(summary):
                summary = t
        seen.add(href)
        items.append({"title": title, "url": href, "published": published, "summary": summary[:400],
                      "source_id": src["id"], "source": src["name"], "tier": src.get("tier", "T2"),
                      "category_hint": src.get("category", "general"),
                      "region": src.get("region", "global"), "lang": src.get("lang", "zh"),
                      "infer_order": False, "list_index": len(items)})
    return items[:60]


def fetch_detail_time(item):
    """抓详情页补发布时间与摘要。"""
    try:
        page = http_get(item["url"], timeout=15, max_bytes=350_000)
    except Exception:
        return item
    for pat in DETAIL_PATTERNS:
        m = re.search(pat, page, flags=re.I)
        if not m:
            continue
        raw = m.group(1).strip()
        if raw.isdigit() and len(raw) == 10:
            item["published"] = datetime.fromtimestamp(int(raw), timezone.utc)
            break
        dt = parse_date(raw)
        if dt:
            item["published"] = dt
            break
    if not item.get("summary"):
        txt = extract_body(page, item["title"])
        if txt:
            item["summary"] = txt
    if not item.get("summary"):
        m = re.search(r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']{30,300})', page)
        if m:
            cand = clean_text(m.group(1), 300)
            if not is_boilerplate(cand):
                item["summary"] = cand
    if not item.get("summary"):
        body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
        for p in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S | re.I):
            txt = clean_text(re.sub(r"<[^>]+>", "", p), 300)
            if len(txt) >= 40 and not is_boilerplate(txt):
                item["summary"] = txt
                break
    return item


BOILERPLATE_HINTS = ("致力于", "门户网站", "版权所有", "公众号", "扫码", "关注我们",
                     "免责声明", "转载", "投稿", "www.", "http", "Copyright", "登录", "注册")


def is_boilerplate(text):
    return sum(1 for h in BOILERPLATE_HINTS if h in text) >= 1


def extract_body(page, title):
    """围绕标题定位正文段落，避开页头推荐与侧栏。"""
    key = re.sub(r"\s+", "", title)[:12]
    pos = page.find(key)
    if pos < 0:
        pos = page.find(re.sub(r"\s+", "", title)[:6])
    seg = page[pos:pos + 9000] if pos >= 0 else page
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", seg, flags=re.S | re.I)
    for p in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S | re.I):
        txt = clean_text(re.sub(r"<[^>]+>", "", p), 300)
        if len(txt) >= 40 and not is_boilerplate(txt):
            return txt
    return ""


# ---------------------------------------------------------------- 处理
def norm_url(u):
    parsed = urllib.parse.urlsplit(u)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query) if not k.lower().startswith(("utm_", "from", "spm"))]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(q), ""))


def title_key(t):
    t = re.sub(r"[\s\u3000·・,，。\.、!！?？:：;；\"'“”‘’()（）\[\]【】<>《》\-—_|/\\]+", "", t.lower())
    return hashlib.sha1(t[:40].encode("utf-8")).hexdigest()


def tokenize(text):
    text = text.lower()
    toks = set(re.findall(r"[a-z][a-z0-9\-]{1,}", text))
    toks = {t for t in toks if t not in STOP_WORDS and len(t) > 2}
    cn = re.sub(r"[^\u4e00-\u9fff]", "", text)
    if len(cn) >= 2:
        toks |= {cn[i:i + 2] for i in range(len(cn) - 1)}
    return toks


# 电商节日、泛化词不作为"同一事件"的实体证据
GENERIC_ENTS = {"amazon", "black friday", "cyber monday", "thanksgiving", "deals",
                "sale", "holiday", "week", "day", "year", "report", "news"}


def similarity(a, b):
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter < 4:
        return 0.0
    return inter / min(len(a), len(b))


def entities(text):
    """抽取标题里的实体线索：英文专名、数字+单位、中文机构名片段。"""
    ent = set()
    for m in re.findall(r"[A-Z][A-Za-z&\.]{1,}(?:\s+[A-Z][A-Za-z&\.]{1,}){0,2}", text):
        ent.add(m.lower())
    for m in re.findall(r"\d+(?:\.\d+)?\s?(?:GWh|MWh|GW|MW|kW|%|B|bn|亿元|万吨|万台|万辆)", text, flags=re.I):
        ent.add(m.lower().replace(" ", ""))
    for m in re.findall(r"[\u4e00-\u9fff]{4,8}(?:集团|公司|时代|能源|科技|电气|汽车|股份)", text):
        ent.add(m)
    return {e for e in ent if e not in GENERIC_ENTS}


SOFT_WORDS = ("how to", "tips", "guide", "guides", "here's how", "review", "reviewed",
              "hands-on", "hand-on", "first drive", "we drove", "road trip", "podcast",
              "webinar", "opinion", "explainer", "winners and losers", "ranked", "best ",
              "试驾", "评测", "推荐", "榜单", "怎么选", "如何选", "用车", "攻略",
              "算账", "划算吗", "怎么算")


def is_soft(title):
    """评测、用车攻略、榜单类内容保留但降权，避免占满要闻区。"""
    t = title.lower()
    return any(w in t for w in SOFT_WORDS)


def names_only(ents):
    """只保留专名类实体：数字+单位（30GW/200MW）太容易撞，不参与合并判断。"""
    return {e for e in ents if not re.fullmatch(r"[\d\.]+[a-z%]*", e)}


def classify(item):
    text = f"{item['title']} {item.get('summary','')}".lower()
    best, best_score = item.get("category_hint") or "general", 0
    for key, _label, words in CATEGORIES:
        score = sum(1 for w in words if w in text)
        if score > best_score:
            best, best_score = key, score
    if item.get("category_hint") in ("general", None) and best_score == 0:
        return "general"
    return best if best_score else (item.get("category_hint") or "general")


PROMO_WORDS = ("deal", "deals", "discount", "black friday", "prime day", "cyber monday",
               "sale", "promo", "coupon", "双十一", "双11", "优惠", "折扣", "秒杀", "满减")


def is_promo(title):
    t = title.lower()
    return any(w in t for w in PROMO_WORDS) or bool(re.search(r"\b\d{1,2}\s?%\s?off\b", t))


COMMON_TOKENS = {"储能", "光伏", "风电", "氢能", "锂电", "电池", "项目", "公司", "企业", "建设",
                 "发展", "行业", "市场", "中国", "国内", "能源", "方案", "动态", "今日", "正式",
                 "发布", "启动", "新型", "首个", "能源网"}


def summary_relevant(title, summary):
    """列表页摘要常常是站点头条推荐，与标题无关时丢弃。

    先用行业通用词剔除噪音再比对，剩下的必须是标题里的个性信息。
    """
    if not summary:
        return False
    a = tokenize(title)
    if not a:
        return True
    b = tokenize(summary)
    core = a - COMMON_TOKENS
    if len(core) >= 4:
        a, thr = core, 0.15
    else:
        thr = 0.25
    return len(a & b) / len(a) >= thr


# ---------------------------------------------------------------- 聚簇匹配
# 媒体标题的修饰套话会稀释词向量，先剥掉再做比对
BOILER_WORDS = ("重磅", "最新", "快讯", "独家", "官宣", "刚刚", "突发", "关注", "解读",
                "观察", "全文", "图解", "一图读懂", "速看", "收藏", "转载", "荐读")
BOILER_RE = re.compile("|".join(BOILER_WORDS) + r"\s*[:：!！]?\s*")
ORG_SUFFIX = ("局", "委", "部", "院", "署", "中心", "集团", "公司", "时代", "能源", "电气",
              "汽车", "股份", "银行", "协会", "联盟", "基金", "控股", "电力")
NUM_RE = re.compile(
    r"(?:(?:US|AU|NZ|HK|RMB|EUR|\$|\u00a5)\s?)?\d+(?:\.\d+)?\s?"
    r"(?:GWh|MWh|GW|MW|kW|GWp|MWp|TWh|GWH|mwh|million|billion|bn|mn|亿元|万吨|万台|万辆|%|\u00a5|元)",
    re.I)


def strip_boiler(title):
    return BOILER_RE.sub("", title).strip(" -—|:：,，")


def doc_anchors(text):
    """政策文件名 / 引号内的固定说法：同一份文件在不同媒体标题里几乎逐字一致，是最强的同事件证据。"""
    out = set()
    for m in re.findall(r"《([^》]{4,50})》", text):
        k = re.sub(r"[\s\u3000·、，,。．\.\-—_/（）()]+", "", m)
        if len(k) >= 4:
            out.add("doc:" + k)
    for m in re.findall(r"[\u201c\"]([^\u201d\"]{8,40})[\u201d\"]", text):
        k = re.sub(r"[\s\u3000·、，,。．\.\-—_/（）()]+", "", m)
        if len(k) >= 8:
            out.add("quo:" + k)
    return out


def numeric_ents(text):
    """规模数字：30GW / 4,000MWh / 6.5亿元。两条标题规模不同基本就是两件事。"""
    out = set()
    for m in NUM_RE.findall(text):
        out.add(m.lower().replace(" ", "").replace(",", ""))
    return out


def subject_ents(text):
    """事件主体的专名：英文连续大写词（AirTrunk / Pacific Blue）、中文机构名（国家能源局 / 宁德时代）。"""
    out = set()
    for m in re.findall(r"[A-Z][A-Za-z&\.]{1,}(?:\s+[A-Z][A-Za-z&\.]{1,}){0,2}", text):
        if m.lower() not in GENERIC_ENTS:
            out.add(m.lower())
    for m in re.findall(r"[\u4e00-\u9fff]{2,8}(?:%s)" % "|".join(ORG_SUFFIX), text):
        if m not in COMMON_TOKENS:
            out.add(m)
    return out


def build_idf(items):
    """按本次候选集算 IDF：常见词（发布/项目/能源）不贡献分数，罕用词（数字/专名）才是证据。"""
    n = max(len(items), 1)
    df = {}
    for it in items:
        for t in it["tokens"]:
            df[t] = df.get(t, 0) + 1
    return {t: math.log((n + 1) / (c + 0.5)) + 0.5 for t, c in df.items()}


def weighted_overlap(a, b, idf):
    """IDF 加权重合度：以较短一侧为分母，衡量关键信息有多少被另一条覆盖。"""
    if not a or not b:
        return 0.0
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    shared = small & large
    if not shared:
        return 0.0
    denom = sum(idf.get(t, 1.0) for t in small)
    if denom <= 0:
        return 0.0
    return sum(idf.get(t, 1.0) for t in shared) / denom


def match_reason(a, b, idf, strict=False):
    """两条标题是否在讲同一件事。命中通道返回依据，否决返回 None。

    顺序：先"关键要素"否决（规模金额、事件主体、核心词），再比标题相似度。
    宁可漏合并（同一事件两条并列），也不要把两件事合成一条。
    """
    if a["anchors"] & b["anchors"]:
        return "同文档"
    # 否决 1：规模/金额对不上（1GW vs 600MW、$650M vs $217M）——同一事件不可能有两个数
    if a["nums"] and b["nums"] and not (a["nums"] & b["nums"]):
        return None
    # 否决 2：事件主体对不上（AirTrunk vs Pacific Blue）
    if a["subjects"] and b["subjects"] and not (a["subjects"] & b["subjects"]):
        return None
    # 否决 3：核心词（语料里少见的词）没有交集——"TOPCon"和"BESS"不是一件事
    if not (a["rare"] & b["rare"]):
        return None
    # 强锚：规模/金额数字与事件主体专名同时对上——同一项目的不同阶段或不同措辞。
    # 数字很难撞车（500MWh 对 500MWh），遇到就基本可认定是同一件事，不必再比标题相似度。
    if (a["nums"] & b["nums"]) and (a["subjects"] & b["subjects"]):
        return "同项目强锚"
    sim = similarity(a["tokens"], b["tokens"])
    w = weighted_overlap(a["tokens"], b["tokens"], idf)
    same_ent = bool((a["nums"] | a["subjects"]) & (b["nums"] | b["subjects"]))
    if strict:
        if sim >= 0.60:
            return "标题近似"
        if same_ent and w >= 0.66 and sim >= 0.40:
            return "同实体"
        return None
    if sim >= 0.52:
        return "标题近似"
    if w >= 0.62 and sim >= 0.38:
        return "加权重合"
    if len(a["rare"] & b["rare"]) >= 2 and w >= 0.50 and sim >= 0.30:
        return "同实体"
    return None


# 聚簇过程中挂在条目上的临时字段，出事件前必须清掉（含 set，不能进 JSON）
CLUSTER_SCRATCH = ("tokens", "ents", "nums", "subjects", "anchors", "rare", "promo", "soft")


def prepare_items(items):
    """聚簇前的统一预处理：切词、抽数字/主体/文档锚点、算 IDF 与"稀有词"。

    返回 idf 表；每条 item 上会写入 CLUSTER_SCRATCH 里的临时字段（出事件前要清掉）。
    抽出来是为了让 tools/eval_cluster.py 能用同一套预处理复现匹配结果。
    """
    for it in items:
        it["tokens"] = tokenize(it["title"])
        it["nums"] = numeric_ents(it["title"])
        it["subjects"] = subject_ents(it["title"])
        it["anchors"] = doc_anchors(strip_boiler(it["title"]))
        it["promo"] = is_promo(it["title"])
        it["soft"] = is_soft(it["title"])
    idf = build_idf(items)
    # 只在语料里出现很少次的实体才算"证据"，像 EPBC Act / Australia 这种满屏都是，不能作为同事件依据
    ent_df, tok_df = {}, {}
    for it in items:
        for e in it["nums"] | it["subjects"]:
            ent_df[e] = ent_df.get(e, 0) + 1
        for t in it["tokens"]:
            tok_df[t] = tok_df.get(t, 0) + 1
    limit = max(3, int(len(items) * 0.01))
    for it in items:
        rare = {e for e in (it["nums"] | it["subjects"]) if ent_df.get(e, 0) <= limit}
        rare |= {t for t in it["tokens"] if tok_df.get(t, 0) <= limit and t not in COMMON_TOKENS}
        it["rare"] = rare
    return idf


def cluster_items(items):
    """标题聚簇：把不同来源报道的同一件事合并成一个事件。

    逐条与簇内已有成员比对（不用并集），并对已成形的簇提高阈值，防止链式误合并。
    """
    idf = prepare_items(items)

    clusters = []
    for it in sorted(items, key=lambda x: x.get("published") or now_utc(), reverse=True):
        best, why = None, None
        for c in clusters:
            same_src = it["source_id"] in c["source_ids"]
            if it["promo"] or c["promo"]:
                continue  # 促销/导购不参与事件合并
            strict = len(c["items"]) >= 2
            for m in c["items"]:
                if same_src:
                    # 同一信源内的重发/转载：只按极高相似度并条，避免同一事件在同一家占两行
                    if similarity(it["tokens"], m["tokens"]) >= 0.72:
                        best, why = c, "同源重发"
                        break
                    continue
                hit = match_reason(it, m, idf, strict=strict)
                if hit:
                    best, why = c, hit
                    break
            if best:
                break
        if best:
            best["items"].append(it)
            best["source_ids"].add(it["source_id"])
            best["reasons"].append(why)
        else:
            clusters.append({"items": [it], "source_ids": {it["source_id"]},
                             "promo": it["promo"], "reasons": []})
    return clusters


def score_cluster(cluster, ref_time):
    """热度 = 独立来源加权和；24 小时内权重 1.0，24-48 小时 0.5，时间未知 0.4。"""
    heat = 0.0
    for it in cluster["items"]:
        w = SOURCE_WEIGHT.get(it.get("tier", "T2"), 1.0)
        pub, unknown = it.get("published"), it.get("time_unknown")
        if it.get("time_inferred"):
            w *= 0.9
        elif unknown or not pub:
            w *= 0.4
        else:
            age = (ref_time - pub).total_seconds() / 3600
            if it.get("floor_filled"):
                # 低频源保底条目（政策原文、半月更机构）发布时点本就落在窗口外，
                # 按 24-48 小时同一档处理，否则一手政策永远进不了要闻。
                w *= 0.5
            elif age > 48:
                w *= 0.3
            elif age > 24:
                w *= 0.5
        heat += w
    if cluster.get("promo"):
        heat *= 0.4  # 导购/促销内容保留但不占热榜
    elif any(i.get("soft") for i in cluster["items"]):
        heat *= 0.5  # 评测/攻略类内容降权
    # 一手信源优先做主报道
    leads = sorted(cluster["items"], key=lambda x: (-SOURCE_WEIGHT.get(x.get("tier", "T2"), 1),
                                                    bool(x.get("time_unknown")),
                                                    -(x["published"] or ref_time).timestamp()))
    return round(heat, 2), leads[0]


def build_events(raw_items, ref_time, hours, seen=None, floor=2):
    """按时间窗筛选后聚簇。未知发布时间的条目用首次发现时间兜底并降权。

    floor：每个信源在窗口内至少保留的最新条数。低频源（周刊/半月更）窗口内常常 0 条，
    若严格按时间窗过滤，日报会只剩几家高频媒体，同事件也就没有第二个来源可合并。
    兜底条目保留真实发布时间（热度自然衰减），并打 floor_filled 标记供报告注明。
    """
    seen = seen or {}
    cutoff = ref_time - timedelta(hours=hours)
    fresh, stale, per_source_unknown = [], [], {}
    for it in raw_items:
        if it.get("published"):
            it.pop("time_unknown", None)
            if it["published"] < cutoff:
                stale.append(it)
                continue
        else:
            first = parse_date(seen.get(it["url"], "")) if seen.get(it["url"]) else None
            if first and first < cutoff:
                continue
            if it.get("infer_order"):
                # 列表页按时间倒序，用列表位置给出近似时间（第一页最新）
                idx = it.get("list_index", 0)
                it["published"] = max((first or ref_time) - timedelta(minutes=idx * 20),
                                      cutoff + timedelta(minutes=5))
                it["time_inferred"] = True
            else:
                cnt = per_source_unknown.get(it["source_id"], 0)
                if cnt >= 25:
                    continue
                per_source_unknown[it["source_id"]] = cnt + 1
                it["time_unknown"] = True
                it["published"] = first or ref_time
        fresh.append(it)

    if floor > 0 and stale:
        have = {}
        for it in fresh:
            have[it["source_id"]] = have.get(it["source_id"], 0) + 1
        stale.sort(key=lambda x: x["published"], reverse=True)
        for it in stale:
            sid = it["source_id"]
            if have.get(sid, 0) >= floor:
                continue
            limit_days = it.get("floor_max_age", FLOOR_MAX_AGE_DAYS)
            if it.get("published") and (ref_time - it["published"]).days > limit_days:
                continue  # 超出时效上限的常驻文献（法规全文/旧规划）不保底
            cp = dict(it)
            cp["floor_filled"] = True
            fresh.append(cp)
            have[sid] = have.get(sid, 0) + 1
        if any(it.get("floor_filled") for it in fresh):
            n = len([i for i in fresh if i.get("floor_filled")])
            print(f"  低频源保底：补入窗口外最新条目 {n} 条")

    clusters = cluster_items(fresh)
    events = []
    for c in clusters:
        heat, lead = score_cluster(c, ref_time)
        for it in c["items"]:
            for k in CLUSTER_SCRATCH:
                it.pop(k, None)
        for k in CLUSTER_SCRATCH:
            c.pop(k, None)
        known = [i for i in c["items"] if not i.get("time_unknown") and not i.get("time_inferred")]
        inferred = [i for i in c["items"] if i.get("time_inferred")]
        events.append({
            "heat": heat,
            "sources": sorted({i["source"] for i in c["items"]}),
            "source_count": len(c["source_ids"]),
            "category": classify(lead),
            "lead": lead,
            "items": sorted(c["items"], key=lambda x: (-SOURCE_WEIGHT.get(x.get("tier", "T2"), 1),
                                                       x.get("time_unknown", False),
                                                       -(x["published"] or ref_time).timestamp())),
            "known_time": bool(known),
            "time_quality": "real" if known else ("inferred" if inferred else "unknown"),
            "latest": max((i["published"] for i in c["items"] if i["published"]), default=ref_time),
        })
    for e in events:
        # 排序分：热度为主，时间可信再加权，让"时间未知"的事件不会挤掉真实今日动态
        factor = {"real": 1.0, "inferred": 0.95, "unknown": 0.55}[e["time_quality"]]
        e["rank_score"] = round(e["heat"] * factor, 3)
    events.sort(key=lambda e: (-e["rank_score"], -e["latest"].timestamp()))
    return events, fresh


def pick_top(events, top, per_source_cap=2, region=None, exclude=()):
    """要闻挑选：限制单个信源在热榜的占比，保证覆盖面。"""
    pool = [e for e in events
            if e not in exclude and (region is None or e["lead"].get("region") == region)]
    picked, used = [], {}
    for e in pool:
        key = e["lead"]["source_id"]
        if used.get(key, 0) >= per_source_cap:
            continue
        picked.append(e)
        used[key] = used.get(key, 0) + 1
        if len(picked) >= top:
            return picked
    for e in pool:
        if e not in picked and len(picked) < top:
            picked.append(e)
    return picked


def mixed_top(events, top):
    """国内外混排：保证国内动态至少占三分之一席位。"""
    cn = pick_top(events, max(1, round(top / 3)), region="cn")
    gl = pick_top(events, top - len(cn), region="global", exclude=cn)
    out = []
    while cn or gl:
        if gl:
            out.append(gl.pop(0))
        if cn and len(out) < top:
            out.append(cn.pop(0))
        if len(out) >= top:
            break
    for e in events:
        if len(out) >= top:
            break
        if e not in out:
            out.append(e)
    return out[:top]


# ---------------------------------------------------------------- 可选 LLM 精排
def llm_config():
    """LLM 配置：优先 NEHOT_LLM_*，其次沿用 LLM_*；未配置 Key 时精排与写作都会自动跳过。"""
    key = os.environ.get("NEHOT_LLM_KEY") or os.environ.get("LLM_API_KEY")
    base = (os.environ.get("NEHOT_LLM_BASE") or os.environ.get("LLM_BASE_URL")
            or "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("NEHOT_LLM_MODEL") or os.environ.get("LLM_MODEL") or "deepseek-chat"
    return key, base, model


def llm_chat(prompt, temperature=0.3, timeout=120):
    """一次 OpenAI 兼容 chat 调用，返回文本内容。"""
    key, base, model = llm_config()
    if not key:
        raise RuntimeError("未配置 NEHOT_LLM_KEY / LLM_API_KEY")
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "temperature": temperature}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{base}/chat/completions", data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]


def _json_array(text):
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return []
    try:
        return json.loads(m.group(0))
    except Exception:
        return []


def llm_rank(events, top_n=30, votes=2, weight=0.5, batch=8):
    """可选 LLM 精排：只对规则分靠前的候选独立打分（多次投票取均值），再与热度融合重排。

    设计取舍：规则分决定"哪些事件值得看"，LLM 分只负责在候选内部重排，避免模型波动
    污染整个榜单；每条候选打 votes 次取均值，抵消单次采样的随机漂移；结果按"标题+首链"
    缓存，重复运行不重复计费。未配置 Key 或全部调用失败时，事件顺序保持规则排序不变。
    """
    key, _, _ = llm_config()
    if not key:
        return events, {"enabled": False, "reason": "未配置 NEHOT_LLM_KEY / LLM_API_KEY"}
    try:
        cache = load_json("llm_rank.json")
    except Exception:
        cache = {}
    cand = list(events[:max(1, top_n)])
    todo = [e for e in cand if _rank_key(e) not in cache]
    scored = len(cand) - len(todo)
    failed = 0
    for start in range(0, len(todo), batch):
        chunk = todo[start:start + batch]
        payload = [{"i": n, "title": event_title(e), "sources": e["sources"][:4],
                    "summary": (e["lead"].get("summary") or "")[:220],
                    "heat": e["heat"]} for n, e in enumerate(chunk)]
        prompt = ("你是新能源行业资深编辑，请判断每条聚合事件对行业从业者的价值，"
                  "综合考虑：技术或政策含金量、可验证的规模数字、是否一手信息、是否只是营销稿。"
                  '只输出 JSON 数组：[{"i":序号,"score":0-10 的整数,"why":"20 字内理由"}]，不要解释。'
                  "事件：" + json.dumps(payload, ensure_ascii=False))
        total = {}
        for _ in range(max(1, votes)):
            try:
                rows = _json_array(llm_chat(prompt, temperature=0.7))
            except Exception as e:
                print(f"[warn] LLM 精排调用失败，保留规则排序：{e}")
                failed += 1
                break
            for row in rows:
                i, sc = row.get("i"), row.get("score")
                if isinstance(i, int) and 0 <= i < len(chunk) and isinstance(sc, (int, float)):
                    total.setdefault(i, []).append(float(sc))
                    chunk[i]["llm_note"] = (row.get("why") or "")[:40]
        for i, vals in total.items():
            if not vals:
                continue
            score = round(sum(vals) / len(vals), 2)
            chunk[i]["llm_score"] = score
            cache[_rank_key(chunk[i])] = {"score": score, "at": now_utc().isoformat()}
            scored += 1
    max_heat = max([e["heat"] for e in cand] + [1.0])
    for e in cand:
        if "llm_score" in e:
            base = e.get("heat", 0.0) * {"real": 1.0, "inferred": 0.95, "unknown": 0.55}.get(e.get("time_quality"), 1.0)
            e["rank_final"] = round(base * (1 - weight) + max_heat * (e["llm_score"] / 10.0) * weight, 3)
    events = sorted(events, key=lambda e: (-e.get("rank_final", e.get("rank_score", e.get("heat", 0.0))),
                                           -e.get("rank_score", 0.0)))
    try:
        save_json("llm_rank.json", cache)
    except Exception:
        pass
    info = {"enabled": True, "candidates": len(cand), "scored": scored,
            "cached": len(cand) - len(todo), "votes": votes, "weight": weight, "failed_batches": failed}
    return events, info


def _rank_key(e):
    return hashlib.sha1((event_title(e) + "|" + e["lead"]["url"]).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 可选 LLM 写作
def llm_polish(events, limit=12):
    """配置了 LLM_API_KEY 才启用：给要闻写中文标题、摘要、推荐理由。"""
    key = os.environ.get("LLM_API_KEY")
    if not key:
        return False
    base = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "deepseek-chat")
    payload_items = [
        {"i": idx, "title": e["lead"]["title"], "summary": e["lead"].get("summary", "")[:300],
         "sources": e["sources"], "heat": e["heat"]}
        for idx, e in enumerate(events[:limit])
    ]
    prompt = (
        "你是新能源行业主编。下面是聚合到的事件，请为每条输出 JSON："
        '{"i":序号,"title":"不超过26字的中文标题","summary":"60-90字中文摘要，讲清技术/规模/主体/意义",'
        '"reason":"20字内推荐理由"}。只输出 JSON 数组，不要解释。事件：'
        + json.dumps(payload_items, ensure_ascii=False)
    )
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "temperature": 0.3}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{base}/chat/completions", data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            content = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]
        arr = json.loads(re.search(r"\[.*\]", content, re.S).group(0))
        for row in arr:
            idx = row.get("i")
            if isinstance(idx, int) and 0 <= idx < len(events):
                events[idx]["ai_title"] = row.get("title") or ""
                events[idx]["ai_summary"] = row.get("summary") or ""
                events[idx]["ai_reason"] = row.get("reason") or ""
        return True
    except Exception as e:
        print(f"[warn] LLM 写作失败，回退规则摘要：{e}")
        return False


# ---------------------------------------------------------------- 输出
def fmt_time(dt):
    if not dt:
        return "时间未知"
    return dt.astimezone(TZ_CN).strftime("%m-%d %H:%M")


def item_time(it):
    if it.get("time_unknown"):
        return "时间未知"
    if it.get("time_inferred"):
        return "约 " + fmt_time(it.get("published"))
    return fmt_time(it.get("published"))


def event_title(e):
    return e.get("ai_title") or e["lead"]["title"]


def event_summary(e):
    if e.get("ai_summary"):
        return e["ai_summary"]
    lead = e["lead"]
    s = lead.get("summary") or ""
    if len(s) > 160:
        s = s[:160].rsplit(" ", 1)[0] + "…"
    if not s:
        extra = f"，另有 {len(e['sources'])-1} 个信源跟进" if len(e["sources"]) > 1 else ""
        s = f"原文未提供摘要，点击标题查看{e['sources'][0]}原文{extra}。"
    return s


def write_report(events, stats, ref_time, hours, top):
    os.makedirs(REPORT_DIR, exist_ok=True)
    day = ref_time.astimezone(TZ_CN).strftime("%Y-%m-%d")
    labels = {k: l for k, l, _ in CATEGORIES}
    lines = [
        f"# NE HOT · 新能源日报 {day}",
        "",
        f"> 时间窗 {hours} 小时 · 收录 {stats.get('window_items', stats['items'])} 条动态 · 聚成 {len(events)} 个事件 · "
        f"覆盖 {stats['sources_ok']} 个信源 · 生成于 {ref_time.astimezone(TZ_CN).strftime('%H:%M')}",
        "",
        "## 今日要闻",
        "",
    ]
    for i, e in enumerate(mixed_top(events, top), 1):
        lines.append(f"**{i}. {event_title(e)}**　`热度 {e['heat']}`　`{e['source_count']} 源`　`{labels.get(e['category'],'综合')}`")
        lines.append("")
        lines.append(event_summary(e))
        lines.append("")
        if e.get("ai_reason"):
            lines.append(f"- 推荐理由：{e['ai_reason']}")
        lines.append(f"- 主报道：[{e['lead']['source']} · {item_time(e['lead'])}]({e['lead']['url']})")
        others = [f"[{x['source']}]({x['url']})" for x in e["items"] if x["url"] != e["lead"]["url"]][:4]
        if others:
            lines.append(f"- 其他信源：{' / '.join(others)}")
        lines.append("")
    lines += ["## 国内动态", ""]
    for i, e in enumerate(pick_top(events, top, region="cn"), 1):
        sign = " · ".join(e["sources"][:3])
        lines.append(f"{i}. **{event_title(e)}**　`热度 {e['heat']}`　`{labels.get(e['category'],'综合')}`　"
                     f"[{e['lead']['source']} · {item_time(e['lead'])}]({e['lead']['url']})")
    lines.append("")
    lines += ["## 海外动态", ""]
    for i, e in enumerate(pick_top(events, top, region="global"), 1):
        lines.append(f"{i}. **{event_title(e)}**　`热度 {e['heat']}`　`{labels.get(e['category'],'综合')}`　"
                     f"[{e['lead']['source']} · {item_time(e['lead'])}]({e['lead']['url']})")
    lines.append("")
    lines += ["## 分类动态", ""]
    for key, label, _ in CATEGORIES + [("general", "综合", [])]:
        subset = [e for e in events if e["category"] == key]
        if not subset:
            continue
        lines += [f"### {label}（{len(subset)}）", ""]
        for e in subset[:6]:
            sign = " · ".join(e["sources"][:3])
            lines.append(f"- **{event_title(e)}** — {sign} · [原文]({e['lead']['url']})")
        lines.append("")
    lines += ["## 信源体检", "", "| 信源 | 分级 | 抓取条数 | 状态 |", "| --- | --- | --- | --- |"]
    for row in stats["source_rows"]:
        lines.append(f"| {row['name']} | {row['tier']} | {row['count']} | {row['status']} |")
    lines += ["", "---", "",
              "NE HOT 由本地引擎生成：抓取 → 判重 → 聚簇 → 热度排序。热度 = 48 小时内独立信源加权和（T1 2.0 / T1.5 1.5 / T2 1.0），24 小时外减半。",
              ""]
    path = os.path.join(REPORT_DIR, f"{day}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path, day


HTML_TPL = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NE HOT · 新能源热点日报 {day}</title>
<style>
:root{{--bg:#0b0f14;--card:#141a22;--line:#22303d;--txt:#e8eef5;--dim:#8fa3b8;--acc:#3ddc97;--warm:#ffb454}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--txt);font-family:-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.65}}
.wrap{{max-width:820px;margin:0 auto;padding:28px 18px 60px}}
header{{border-bottom:1px solid var(--line);padding-bottom:18px;margin-bottom:22px}}
h1{{font-size:26px;margin:0 0 6px}}
.logo{{color:var(--acc);font-weight:800;letter-spacing:1px}}
.meta{{color:var(--dim);font-size:13px}}
.stat{{display:flex;gap:14px;margin-top:14px;flex-wrap:wrap}}
.stat div{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 14px;font-size:13px}}
.stat b{{color:var(--acc);font-size:17px;margin-right:4px}}
h2{{font-size:17px;margin:34px 0 12px;color:var(--warm)}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:12px}}
.card h3{{margin:0 0 8px;font-size:16px;line-height:1.45}}
.card p{{margin:0 0 10px;color:#c6d3e0;font-size:14px}}
.tags{{display:flex;gap:8px;flex-wrap:wrap;font-size:12px;margin-bottom:10px}}
.tag{{padding:2px 9px;border-radius:999px;background:#1d2732;color:var(--dim);border:1px solid var(--line)}}
.tag.hot{{color:#0b0f14;background:var(--acc);border-color:var(--acc);font-weight:700}}
.tag.cat{{color:var(--warm)}}
.src{{font-size:12px;color:var(--dim)}}
.src a{{color:#7fd4ff;text-decoration:none;margin-right:8px}}
.row{{display:flex;justify-content:space-between;gap:10px;font-size:13px;padding:7px 0;border-bottom:1px dashed #1c2530}}
.row:last-child{{border:none}}
footer{{margin-top:40px;color:var(--dim);font-size:12px;border-top:1px solid var(--line);padding-top:16px}}
</style></head><body><div class="wrap">
<header>
<h1><span class="logo">NE HOT</span> · 新能源热点日报</h1>
<div class="meta">{day} · 时间窗 {hours}h · 更新 {updated}</div>
<div class="stat"><div><b>{items}</b>条动态</div><div><b>{events}</b>个事件</div><div><b>{sources}</b>个信源</div></div>
</header>
<h2>今日要闻</h2>
{top_cards}
<h2>国内动态</h2>
{cn_block}
<h2>海外动态</h2>
{gl_block}
<h2>分类动态</h2>
{cat_blocks}
<h2>信源体检</h2>
<div class="card">{health}</div>
<footer>NE HOT 本地引擎 · 抓取 → 判重 → 聚簇 → 热度排序。热度为 48 小时内独立信源加权和，24 小时外减半；同一事件多源报道只算一次。</footer>
</div></body></html>"""


def write_site(events, stats, ref_time, hours, top):
    os.makedirs(SITE_DIR, exist_ok=True)
    day = ref_time.astimezone(TZ_CN).strftime("%Y-%m-%d")
    labels = {k: l for k, l, _ in CATEGORIES}

    def card(e):
        others = "".join(f'<a href="{i["url"]}" target="_blank">{i["source"]}</a>'
                         for i in e["items"][1:4])
        reason = f'<p style="color:#ffb454;font-size:13px">💡 {e["ai_reason"]}</p>' if e.get("ai_reason") else ""
        stamp = item_time(e["lead"])
        return (f'<div class="card"><div class="tags"><span class="tag hot">热度 {e["heat"]}</span>'
                f'<span class="tag">{e["source_count"]} 源</span>'
                f'<span class="tag cat">{labels.get(e["category"],"综合")}</span>'
                f'<span class="tag">{stamp}</span></div>'
                f'<h3><a href="{e["lead"]["url"]}" target="_blank" style="color:inherit;text-decoration:none">{event_title(e)}</a></h3>'
                f'<p>{event_summary(e)}</p>{reason}'
                f'<div class="src">主报道：{e["lead"]["source"]}　{others}</div></div>')

    top_cards = "\n".join(card(e) for e in mixed_top(events, top))

    def region_block(region, cap=8):
        rows = "".join(
            f'<div class="row"><a href="{e["lead"]["url"]}" target="_blank" style="color:#c6d3e0;text-decoration:none">{event_title(e)[:60]}</a>'
            f'<span style="color:#8fa3b8;white-space:nowrap">{item_time(e["lead"])} · {e["heat"]}</span></div>'
            for e in pick_top(events, cap, region=region))
        return rows or '<div class="row">本时间窗内暂无</div>'

    cn_block, gl_block = region_block("cn"), region_block("global")
    blocks = []
    for key, label, _ in CATEGORIES + [("general", "综合", [])]:
        subset = [e for e in events if e["category"] == key]
        if not subset:
            continue
        rows = "".join(
            f'<div class="row"><a href="{e["lead"]["url"]}" target="_blank" style="color:#c6d3e0;text-decoration:none">{event_title(e)[:52]}</a>'
            f'<span style="color:#8fa3b8;white-space:nowrap">{e["heat"]}</span></div>'
            for e in subset[:8])
        blocks.append(f'<div class="card"><h3 style="color:#ffb454">{label}（{len(subset)}）</h3>{rows}</div>')
    health = "".join(
        f'<div class="row"><span>{r["name"]} <span style="color:#5c6f83">· {r["tier"]}</span></span>'
        f'<span style="color:{"#3ddc97" if r["status"]=="正常" else "#ff6b6b"}">{r["count"]} 条 · {r["status"]}</span></div>'
        for r in stats["source_rows"])
    html_doc = HTML_TPL.format(day=day, hours=hours, updated=ref_time.astimezone(TZ_CN).strftime("%H:%M"),
                               items=stats.get("window_items", stats["items"]), events=len(events), sources=stats["sources_ok"],
                               top_cards=top_cards, cn_block=cn_block, gl_block=gl_block,
                               cat_blocks="\n".join(blocks), health=health)
    path = os.path.join(SITE_DIR, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_doc)
    return path


def save_json(name, obj):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)


def load_json(name):
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def wechat_candidates():
    """公众号清单里的候选（用于给出"还差几个号"的提示）。"""
    p = os.path.join(CONFIG_DIR, "wechat_sources.json")
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f).get("accounts", [])
    except Exception:
        return []


def load_wechat_sources():
    """公众号通过外部 RSS 桥接入，只有填了 rss 且 enabled 的才参与抓取。

    NE HOT 不直连微信：直连会触发账号风控，且需要维持登录态，
    不适合放在开源仓库里做默认行为。见 docs/WECHAT.md。
    """
    out = []
    for w in wechat_candidates():
        if not w.get("enabled") or not w.get("rss"):
            continue
        out.append({
            "name": w["name"],
            "kind": "rss",
            "url": w["rss"],
            "tier": w.get("tier", "T2"),
            "category": w.get("category", "general"),
            "region": "cn",
            "lang": "zh",
            "enabled": True,
        })
    return out


def load_manual_items(errors=None):
    """人工精选条目：手填 data/manual.json，适合放公众号等没有 RSS 的内容。

    人挑出来的东西天然比算法更懂什么重要，可作为热点判断的校准基准。
    """
    p = os.path.join(DATA_DIR, "manual.json")
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        if errors is not None:
            errors.append(("人工精选", f"配置读取失败：{e}"))
        return []
    out = []
    for it in data.get("items", []):
        if not it.get("url") or not it.get("title"):
            continue
        out.append({
            "title": clean_text(it["title"], 200),
            "url": it["url"].strip(),
            "published": parse_date(it.get("published")) if it.get("published") else None,
            "summary": clean_text(it.get("summary", ""), 600),
            "source_id": "manual",
            "source": it.get("source", "人工精选"),
            "tier": it.get("tier", "T1.5"),
            "category_hint": it.get("category_hint", "general"),
            "region": it.get("region", "cn"),
            "lang": it.get("lang", "zh"),
        })
    return out


# ---------------------------------------------------------------- 主流程
def run(hours=48, top=10, with_detail=True, offline=False, floor=2,
        llm_rank_on=False, llm_top=30, llm_votes=2, llm_weight=0.5):
    with open(sources_path(), encoding="utf-8") as f:
        config = json.load(f)
    sources = [s for s in config["sources"] if s.get("enabled", True)]
    wx = load_wechat_sources()
    if wx:
        sources.extend(wx)
    total_wx = len(wechat_candidates())
    ref_time = now_utc()
    errors = []
    seen = {}
    if os.path.exists(os.path.join(DATA_DIR, "seen.json")):
        try:
            seen = load_json("seen.json")
        except Exception:
            seen = {}

    if offline:
        raw_items = load_json("raw.json")
        for it in raw_items:
            it["published"] = load_dt(it.get("published"))
        events, fresh = build_events(raw_items, ref_time, hours, seen)
        stats = load_json("stats.json")
    else:
        all_items = []
        if total_wx:
            if wx:
                print(f"  公众号  {len(wx)}/{total_wx} 个已通过 RSS 桥接入")
            else:
                print(f"  公众号  0/{total_wx} 个已接入（清单 config/wechat_sources.json，接法 docs/WECHAT.md）")
        for src in sources:
            batch = fetch_rss(src, errors) if src["kind"] == "rss" else fetch_html_list(src, errors)
            print(f"  {src['name']:<20} {len(batch):>3} 条")
            all_items.extend(batch)

        manual = load_manual_items(errors)
        if manual:
            print(f"  {'人工精选':<20} {len(manual):>3} 条")
            all_items.extend(manual)

        # 判重
        seen_url, seen_title, uniq = set(), set(), []
        for it in all_items:
            u, t = norm_url(it["url"]), title_key(it["title"])
            if u in seen_url or t in seen_title:
                continue
            seen_url.add(u); seen_title.add(t)
            it["url"] = u.strip()
            if it.get("summary") and not summary_relevant(it["title"], it["summary"]):
                it["summary"] = ""
            uniq.append(it)

        # 详情页补时间 / 正文摘要
        if with_detail:
            kind_of = {s["id"]: s["kind"] for s in sources}
            need, per_src = [], {}
            for it in uniq:
                miss_time = not it["published"]
                miss_sum = not it.get("summary") and kind_of.get(it["source_id"]) == "html"
                if not (miss_time or miss_sum):
                    continue
                n = per_src.get(it["source_id"], 0)
                if n >= 30:
                    continue
                per_src[it["source_id"]] = n + 1
                need.append(it)
            need = need[:150]
            if need:
                print(f"  补详情页（时间/摘要）：{len(need)} 条…")
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                    list(ex.map(fetch_detail_time, need))
            for it in uniq:
                if it.get("summary") and not summary_relevant(it["title"], it["summary"]):
                    it["summary"] = ""

        rows = []
        for src in sources:
            c = len([it for it in uniq if it["source_id"] == src["id"]])
            err = next((e[1] for e in errors if e[0] == src["name"]), None)
            rows.append({"name": src["name"], "tier": src.get("tier", "T2"), "count": c,
                         "status": "异常" if (err or c == 0) else "正常"})
        stats = {"items": len(uniq), "sources_ok": len([r for r in rows if r["status"] == "正常"]),
                 "source_rows": rows, "errors": errors}
        events, fresh = build_events(uniq, ref_time, hours, seen, floor=floor)
        stats["window_items"] = len(fresh)
        stamp = ref_time.isoformat()
        for it in uniq:
            seen.setdefault(it["url"], stamp)
        if len(seen) > 20000:
            seen = dict(sorted(seen.items(), key=lambda kv: kv[1], reverse=True)[:20000])
        save_json("seen.json", seen)
        save_json("raw.json", uniq)

    if llm_rank_on:
        print(f"  LLM 精排：候选 {min(len(events), llm_top)} 条 / 投票 {llm_votes} 次 / 权重 {llm_weight}")
        events, rank_info = llm_rank(events, top_n=llm_top, votes=llm_votes, weight=llm_weight)
        stats["llm_rank"] = rank_info
        if rank_info.get("enabled"):
            print(f"  精排完成：打分 {rank_info['scored']} 条（缓存命中 {rank_info['cached']} 条）")
    else:
        stats["llm_rank"] = {"enabled": False, "reason": "未开启（--llm-rank）"}
    llm_polish(events)
    stats["window_items"] = len(fresh)
    stats["events"] = len(events)
    stats["multi_source_events"] = len([e for e in events if e.get("source_count", 1) > 1])
    stats["merge_rate"] = round(100 * (1 - len(events) / max(len(fresh), 1)), 1)
    stats["floor_filled"] = len([i for i in fresh if i.get("floor_filled")])
    save_json("stats.json", stats)
    save_json("events.json", [{"heat": e["heat"], "rank_score": e["rank_score"],
                               "llm_score": e.get("llm_score"), "rank_final": e.get("rank_final"), "title": event_title(e),
                               "summary": event_summary(e), "category": e["category"],
                               "sources": e["sources"], "known_time": e["known_time"],
                               "lead_url": e["lead"]["url"], "items": e["items"]} for e in events])

    report_path, day = write_report(events, stats, ref_time, hours, top)
    site_path = write_site(events, stats, ref_time, hours, top)

    print(f"\n✅ 今日收录 {stats['items']} 条，聚成 {len(events)} 个事件，有效信源 {stats['sources_ok']} 个")
    print(f"   日报：{report_path}")
    print(f"   站点：{site_path}")
    if errors:
        print("\n⚠️ 信源异常：")
        for name, msg in errors:
            print(f"   - {name}: {msg[:80]}")
    return events


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="NE HOT 新能源热点聚合引擎")
    ap.add_argument("--hours", type=int, default=48, help="时间窗（小时），默认 48")
    ap.add_argument("--top", type=int, default=10, help="今日要闻条数，默认 10")
    ap.add_argument("--no-detail", action="store_true", help="跳过详情页补时间")
    ap.add_argument("--offline", action="store_true", help="用上次抓取数据重生成报告")
    ap.add_argument("--llm-rank", action="store_true",
                    help="启用可选 LLM 精排（需配置 NEHOT_LLM_KEY）")
    ap.add_argument("--llm-top", type=int, default=30, help="参与精排的候选条数，默认 30")
    ap.add_argument("--llm-votes", type=int, default=2, help="每条候选独立打分数，默认 2")
    ap.add_argument("--llm-weight", type=float, default=0.5, help="LLM 分在融合排序中的权重，默认 0.5")
    ap.add_argument("--source-floor", type=int, default=2,
                    help="每个信源在时间窗内至少保留的最新条数（0 关闭），默认 2")
    a = ap.parse_args()
    print(f"NE HOT 开始抓取（时间窗 {a.hours}h，信源 {len(json.load(open(sources_path(), encoding='utf-8'))['sources'])} 个）…")
    run(hours=a.hours, top=a.top, with_detail=not a.no_detail, offline=a.offline,
        floor=a.source_floor, llm_rank_on=a.llm_rank, llm_top=a.llm_top,
        llm_votes=a.llm_votes, llm_weight=a.llm_weight)
