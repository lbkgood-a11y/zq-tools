import difflib
import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_dotenv(env_path):
    """轻量加载同目录 .env 文件，不覆盖已有环境变量。"""
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


load_dotenv(os.path.join(BASE_DIR, ".env"))

# ================= 配置区 =================
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "替换成你的API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
FEISHU_WEBHOOK = os.getenv("FEISHU_WEBHOOK", "")  # 可选：填入飞书机器人 Webhook

SEEN_FILE = os.path.join(BASE_DIR, "seen_ids.json")
POOL_FILE = os.path.join(BASE_DIR, "demands_pool.jsonl")  # 长期结构化需求库
MIN_SCORE = int(os.getenv("MIN_SCORE", "7"))  # 只保留 >= MIN_SCORE 的硬核需求
MIN_PRE_SIGNAL = int(os.getenv("MIN_PRE_SIGNAL", "3"))  # 本地痛点预评分门槛
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "4"))  # Agent 并发打分线程数
IGNORE_SEEN = os.getenv("IGNORE_SEEN", "0") == "1"  # 设为 1 可忽略历史去重，便于调试

# 数据源开关（默认主抓国内本土实战源；如需兼顾海外可把 ENABLE_REDDIT 设为 1）
ENABLE_CN = os.getenv("ENABLE_CN", "1") == "1"
ENABLE_REDDIT = os.getenv("ENABLE_REDDIT", "0") == "1"
ENABLE_HN = os.getenv("ENABLE_HN", "0") == "1"
ENABLE_V2EX = os.getenv("ENABLE_V2EX", "0") == "1"

# 福步外贸高信号业务与工具板块
FOB_FORUMS = [
    ("2", "福步·出口交流"),
    ("5", "福步·单证"),
    ("12", "福步·外贸财务"),
    ("63", "福步·外贸软件"),
    ("150", "福步·AI外贸应用"),
    ("214", "福步·邮件群发"),
]

# 监控的海外 Subreddit（当 ENABLE_REDDIT=1 时启用）
SUBREDDITS = [
    "FulfillmentByAmazon", "ecommerce", "shopify", "dropship", "EtsySellers",
    "excel", "googlesheets", "n8n", "zapier", "socialmediamarketing",
]

# ================= 两阶段启发式预筛词库 =================
# 1) 硬噪音黑名单：命中直接前置剔除，绝不浪费详情抓取和 LLM Token
ZH_NOISE_PATTERNS = (
    "同城会", "报名沙龙", "年度大课", "研习会", "峰会门票", "版规", "活动集合",
    "整理福步", "零元购", "薅羊毛", "USB HUB", "路由器", "显卡", "主板",
    "默认浏览器", "注册表", "看图软件", "系统崩溃", "蓝屏", "驱动", "快捷键失效",
    "干了半年没开单", "求职", "招聘", "诚聘", "薪资", "找工作", "跳槽",
    "新人求指点", "入行指南", "大家怎么推广自己的软件", "买单怎么选", "有无单放货",
    "订舱代理联系不上", "哪个机构", "怎么注册使用", "钓鱼邮件",
)

EN_NOISE_PATTERNS = (
    "looking for a job", "hiring", "for hire", "weekly newbie", "store critique",
    "starting an online business", "career pivot", "give me feedback on my",
)

# 2) 中文痛点三层加权信号词
ZH_ACTION_WORDS = (  # +3分：脏活/批量/自动化动作
    "批量", "自动", "手动", "每天", "重复", "繁琐", "核对", "对账", "核算",
    "汇总", "提取", "导出", "抓取", "爬虫", "监控", "分拣", "排版", "重命名",
    "去重", "清洗", "套模板", "模板", "生成pdf", "群发", "同步", "整理",
    "归档", "合并", "拆分", "比对", "校验", "防错", "统计", "分析",
)
ZH_BUSINESS_WORDS = (  # +2分：离钱近的业务对象/载体
    "excel", "表格", "wps", "pdf", "1688", "订单", "库存", "运费", "报价",
    "发票", "票据", "退货", "索赔", "主图", "详情页", "a+", "合规", "评论",
    "差评", "线索", "展商", "客户名单", "开发信", "sku", "面单", "打单",
    "报税", "单证", "报关", "装箱单", "提单", "核销", "退税", "结汇",
    "外贸", "跨境", "电商", "亚马逊", "拼多多", "淘宝", "抖店", "小红书",
    "客服", "选品", "采购", "erp", "领英", "whatsapp", "海关数据", "邮箱",
)
ZH_INTENT_WORDS = (  # +2分：明确求助/痛感/替代付费信号
    "有没有工具", "求推荐", "有什么软件", "有什么工具", "怎么批量", "怎么自动",
    "怎么解决", "太慢", "太费时间", "耗时", "易错", "防错", "替代", "太贵",
    "收费", "插件", "脚本", "工作流", "工具", "软件", "痛点", "效率", "求助",
)
ZH_PENALTY_WORDS = (  # -3分：泛聊/软文/教程/晒单降权
    "超级话题", "入门指南", "大家怎么看", "案例分享", "实测讨论", "复盘",
    "心得", "聊聊", "开源", "免费分享", "教程", "测试结果", "广告贴",
)

# 3) 英文痛点三层加权信号词（当 ENABLE_REDDIT=1 / ENABLE_HN=1 时使用）
EN_ACTION_WORDS = (
    "automate", "automation", "manual", "tedious", "repetitive", "batch", "bulk",
    "scrape", "scraper", "sync", "monitor", "reconcile", "export", "extract",
    "template", "workflow", "invoice", "clean up", "normalize",
)
EN_INTENT_WORDS = (
    "is there a tool", "looking for a tool", "pay for", "willing to pay",
    "alternative to", "plugin", "extension", "too expensive", "hours every",
    "how do you handle", "how can i", "any tool", "spreadsheet", "pdf",
)
EN_PENALTY_WORDS = (
    "i built a free", "open-sourced", "show hn", "tell hn", "my journey",
    "case study", "ama", "looking for 3", "free beta",
)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
REDDIT_RSS_HEADERS = {
    "User-Agent": "python:demand-radar:v1.0 (by /u/demand_radar_bot)",
    "Accept": "application/atom+xml, application/xml;q=0.9, */*;q=0.8",
}
# ==========================================


def load_seen():
    if IGNORE_SEEN or not os.path.exists(SEEN_FILE):
        return []
    with open(SEEN_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
        return list(dict.fromkeys(data))


def save_seen(seen_list):
    if IGNORE_SEEN:
        return
    deduped = list(dict.fromkeys(seen_list))[-3000:]  # 按插入顺序保留最近 3000 条防膨胀
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(deduped, f, ensure_ascii=False)


def append_demands_pool(high_value_items):
    """将高价值需求持久化沉淀到 demands_pool.jsonl，方便长期统计高频重复痛点。"""
    existing_ids = set()
    if os.path.exists(POOL_FILE):
        with open(POOL_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    existing_ids.add(json.loads(line).get("id"))
                except Exception:
                    pass
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    added = 0
    with open(POOL_FILE, "a", encoding="utf-8") as f:
        for h in high_value_items:
            if h["id"] in existing_ids:
                continue
            record = {
                "id": h["id"],
                "date": now_str,
                "source": h["source"],
                "title": h["title"],
                "url": h["url"],
                "pre_signal": h.get("pre_signal", 0),
                **h["analysis"],
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            existing_ids.add(h["id"])
            added += 1
    return added


def strip_html(raw_html):
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def score_zh_pain_signal(title, content=""):
    """对中文帖子做零成本痛点强度预评分，同时过滤硬噪音。"""
    t_low = (title or "").lower()
    full_low = f"{title} {content}".lower()

    if any(p.lower() in t_low for p in ZH_NOISE_PATTERNS):
        return -99, []

    score = 0
    hits = []

    action_hits = [w for w in ZH_ACTION_WORDS if w in full_low]
    biz_hits = [w for w in ZH_BUSINESS_WORDS if w in full_low]
    intent_hits = [w for w in ZH_INTENT_WORDS if w in full_low]
    penalty_hits = [w for w in ZH_PENALTY_WORDS if w in t_low]

    if action_hits:
        score += min(len(action_hits), 3) * 3
        hits.extend(action_hits[:2])
    if biz_hits:
        score += min(len(biz_hits), 3) * 2
        hits.extend(biz_hits[:2])
    if intent_hits:
        score += min(len(intent_hits), 2) * 2
        hits.extend(intent_hits[:2])

    # 问句/求助格式加分（真实业务卡点多为提问）
    if any(q in title for q in ("?", "？", "怎么", "如何", "请问", "求", "求助")):
        score += 1

    # 强组合奖励：同时包含「脏活动作」+「业务载体」说明场景非常具象
    if action_hits and biz_hits:
        score += 2

    if penalty_hits:
        score -= len(penalty_hits) * 3

    return score, list(dict.fromkeys(hits))[:4]


def score_en_pain_signal(title, content=""):
    """对英文帖子做零成本痛点强度预评分。"""
    t_low = (title or "").lower()
    full_low = f"{title} {content}".lower()

    if any(p in t_low for p in EN_NOISE_PATTERNS):
        return -99, []

    score = 0
    hits = []
    action_hits = [w for w in EN_ACTION_WORDS if w in full_low]
    intent_hits = [w for w in EN_INTENT_WORDS if w in full_low]
    penalty_hits = [w for w in EN_PENALTY_WORDS if w in t_low]

    if action_hits:
        score += min(len(action_hits), 3) * 3
        hits.extend(action_hits[:2])
    if intent_hits:
        score += min(len(intent_hits), 3) * 2
        hits.extend(intent_hits[:2])
    if "?" in title:
        score += 1
    if action_hits and intent_hits:
        score += 2
    if penalty_hits:
        score -= len(penalty_hits) * 3

    return score, list(dict.fromkeys(hits))[:4]


def dedupe_candidates(candidates, sim_threshold=0.78):
    """按痛点预分降序排列，并过滤同批次高度相似的重复标题。"""
    ordered = sorted(candidates, key=lambda x: x.get("pre_signal", 0), reverse=True)
    kept = []
    seen_titles = []
    for item in ordered:
        norm = re.sub(r"[\W_]+", "", item["title"].lower())
        if not norm:
            continue
        is_dup = False
        for prev in seen_titles:
            if difflib.SequenceMatcher(None, norm, prev).ratio() >= sim_threshold:
                is_dup = True
                break
        if not is_dup:
            seen_titles.append(norm)
            kept.append(item)
    return kept


# ================= 国内本土数据源 =================

def fetch_wearesellers(seen_set, max_items=12):
    """知无不言：同时扫描「待回答未解决」+「最新问题」，按痛点预分择优抓取正文。"""
    items = []
    urls = [
        ("unresponsive", "https://www.wearesellers.com/explore/sort_type-unresponsive"),
        ("new", "https://www.wearesellers.com/explore/sort_type-new"),
    ]
    local_seen = set()
    scored_pool = []

    for tag, list_url in urls:
        try:
            resp = requests.get(list_url, headers=DEFAULT_HEADERS, timeout=15)
            if resp.status_code != 200:
                print(f"[知无不言-{tag}] 请求失败: HTTP {resp.status_code}")
                continue
            resp.encoding = "utf-8"
            matches = re.findall(
                r'href="(https?://www\.wearesellers\.com/question/(\d+)|/question/(\d+))"[^>]*>(.*?)</a>',
                resp.text,
                re.S,
            )
            for href, id1, id2, txt in matches:
                qid = id1 or id2
                title = strip_html(txt)
                if not qid or len(title) < 6 or qid in local_seen:
                    continue
                local_seen.add(qid)
                pid = f"ws_{qid}"
                if pid in seen_set:
                    continue
                pre_score, hits = score_zh_pain_signal(title)
                if tag == "unresponsive" and pre_score > 0:
                    pre_score += 1  # 未解决的提问痛点价值更高
                if pre_score >= MIN_PRE_SIGNAL:
                    url = href if href.startswith("http") else f"https://www.wearesellers.com{href}"
                    scored_pool.append((pre_score, hits, pid, title, url))
        except Exception as e:
            print(f"[知无不言-{tag}] 抓取失败: {e}")

    scored_pool.sort(key=lambda x: x[0], reverse=True)
    selected = scored_pool[:max_items]

    for pre_score, hits, pid, title, url in selected:
        content = ""
        try:
            dr = requests.get(url, headers=DEFAULT_HEADERS, timeout=12)
            if dr.status_code == 200:
                dr.encoding = "utf-8"
                boxes = re.findall(r'<div[^>]+class="[^"]*markitup-box[^"]*"[^>]*>(.*?)</div>', dr.text, re.S)
                if boxes:
                    main_body = strip_html(boxes[0])[:900]
                    replies = [strip_html(b)[:180] for b in boxes[1:3] if len(strip_html(b)) > 15]
                    content = main_body
                    if replies:
                        content += "\n【前排回复摘录】" + " | ".join(replies)
            time.sleep(0.35)
        except Exception:
            pass
        items.append({
            "id": pid,
            "source": "知无不言",
            "title": title,
            "content": content,
            "url": url,
            "pre_signal": pre_score,
            "signal_hits": hits,
        })

    print(f"[知无不言] 扫描 {len(local_seen)} 条，预筛达标 {len(scored_pool)} 条，择优入选 {len(items)} 条")
    return items


def fetch_appinn(seen_set, max_items=10):
    """小众软件「问题求助」：强业务/批量痛点预筛 + 提取主帖与前排共鸣回复。"""
    items = []
    total_topics = 0
    scored_pool = []
    try:
        for page in range(3):
            url = f"https://meta.appinn.net/c/wen-ti-qiu-zhu/7.json?page={page}"
            resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=15)
            if resp.status_code != 200:
                print(f"[小众软件] 第 {page + 1} 页请求失败: HTTP {resp.status_code}")
                break
            topics = resp.json().get("topic_list", {}).get("topics", [])
            total_topics += len(topics)
            for t in topics:
                tid = t.get("id")
                title = (t.get("title") or "").strip()
                if not tid or t.get("pinned") or not title:
                    continue
                pid = f"appinn_{tid}"
                if pid in seen_set:
                    continue
                excerpt = strip_html(t.get("excerpt") or "")
                pre_score, hits = score_zh_pain_signal(title, excerpt)
                # 小众软件偏极客/个人小工具，要求必须命中「批量/自动动作词」或「高分预筛 >= 5」
                has_action = any(w in f"{title} {excerpt}".lower() for w in ZH_ACTION_WORDS)
                if pre_score >= max(MIN_PRE_SIGNAL + 1, 4) and has_action:
                    scored_pool.append((pre_score, hits, pid, tid, title, excerpt))
    except Exception as e:
        print(f"[小众软件·求工具] 抓取失败: {e}")

    scored_pool.sort(key=lambda x: x[0], reverse=True)
    for pre_score, hits, pid, tid, title, excerpt in scored_pool[:max_items]:
        content = excerpt
        try:
            dr = requests.get(f"https://meta.appinn.net/t/{tid}.json", headers=DEFAULT_HEADERS, timeout=12)
            if dr.status_code == 200:
                posts = dr.json().get("post_stream", {}).get("posts", [])
                if posts:
                    main_body = strip_html(posts[0].get("cooked") or "")[:900]
                    replies = [
                        strip_html(p.get("cooked") or "")[:180]
                        for p in posts[1:3]
                        if len(strip_html(p.get("cooked") or "")) > 12
                    ]
                    content = main_body
                    if replies:
                        content += "\n【前排回复摘录】" + " | ".join(replies)
            time.sleep(0.3)
        except Exception:
            pass
        items.append({
            "id": pid,
            "source": "小众软件·求工具",
            "title": title,
            "content": content,
            "url": f"https://meta.appinn.net/t/topic/{tid}",
            "pre_signal": pre_score,
            "signal_hits": hits,
        })

    print(f"[小众软件·求工具] 扫描 {total_topics} 条，预筛达标 {len(scored_pool)} 条，择优入选 {len(items)} 条")
    return items


def fetch_fob(seen_set, max_per_forum=5):
    """福步外贸多板块：覆盖出口交流、单证、外贸财务、外贸软件、AI外贸应用、邮件群发。"""
    items = []
    for fid, label in FOB_FORUMS:
        try:
            url = f"https://bbs.fobshanghai.com/forum-{fid}-1.html"
            resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=15)
            if resp.status_code != 200:
                print(f"[{label}] 请求失败: HTTP {resp.status_code}")
                continue
            resp.encoding = "gbk"
            matches = re.findall(
                r'<a[^>]+href="(?:https://bbs\.fobshanghai\.com/)?thread-(\d+)-1-1\.html"[^>]*>(.*?)</a>',
                resp.text,
                re.S,
            )
            local_seen = set()
            scored_pool = []
            for tid, txt in matches:
                title = strip_html(txt)
                if not title or re.match(r"^\d{4}-\d{1,2}-\d{1,2}", title) or len(title) < 6 or tid in local_seen:
                    continue
                local_seen.add(tid)
                pid = f"fob_{tid}"
                if pid in seen_set:
                    continue
                pre_score, hits = score_zh_pain_signal(title)
                # 外贸软件/AI应用/单证/财务板块天然聚焦业务与工具，门槛微调更灵敏
                min_bar = MIN_PRE_SIGNAL if fid in ("2",) else max(MIN_PRE_SIGNAL - 1, 2)
                if pre_score >= min_bar:
                    scored_pool.append((pre_score, hits, pid, title, f"https://bbs.fobshanghai.com/thread-{tid}-1-1.html"))

            scored_pool.sort(key=lambda x: x[0], reverse=True)
            sub_items = []
            for pre_score, hits, pid, title, turl in scored_pool[:max_per_forum]:
                content = ""
                try:
                    dr = requests.get(turl, headers=DEFAULT_HEADERS, timeout=12)
                    if dr.status_code == 200:
                        dr.encoding = "gbk"
                        msgs = re.findall(r'<div[^>]+class="t_msgfont"[^>]*>(.*?)</div>', dr.text, re.S)
                        if msgs:
                            main_body = strip_html(msgs[0])[:900]
                            replies = [
                                strip_html(m)[:180]
                                for m in msgs[1:3]
                                if "归档内容" not in strip_html(m) and len(strip_html(m)) > 15
                            ]
                            content = main_body
                            if replies:
                                content += "\n【前排回复摘录】" + " | ".join(replies)
                    time.sleep(0.35)
                except Exception:
                    pass
                sub_items.append({
                    "id": pid,
                    "source": label,
                    "title": title,
                    "content": content,
                    "url": turl,
                    "pre_signal": pre_score,
                    "signal_hits": hits,
                })
            print(f"[{label}] 扫描 {len(local_seen)} 条，预筛达标 {len(scored_pool)} 条，择优入选 {len(sub_items)} 条")
            items.extend(sub_items)
            time.sleep(0.5)
        except Exception as e:
            print(f"[{label}] 抓取失败: {e}")
    return items


# ================= 海外与可选数据源 =================

def fetch_hacker_news(seen_set):
    items = []
    url = "https://hn.algolia.com/api/v1/search_by_date?tags=ask_hn&hitsPerPage=50"
    try:
        resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=15)
        if resp.status_code != 200:
            print(f"[Hacker News] 请求失败: HTTP {resp.status_code}")
            return items
        hits = resp.json().get("hits", [])
        for h in hits:
            oid = h.get("objectID")
            if not oid:
                continue
            pid = f"hn_{oid}"
            if pid in seen_set:
                continue
            title = h.get("title") or ""
            content = strip_html(h.get("story_text") or "")
            pre_score, sig_hits = score_en_pain_signal(title, content)
            if pre_score >= MIN_PRE_SIGNAL:
                items.append({
                    "id": pid,
                    "source": "Ask HN",
                    "title": title,
                    "content": content[:900],
                    "url": f"https://news.ycombinator.com/item?id={oid}",
                    "pre_signal": pre_score,
                    "signal_hits": sig_hits,
                })
        print(f"[Hacker News] 扫描 {len(hits)} 条 Ask HN，预筛达标 {len(items)} 条")
    except Exception as e:
        print(f"[Hacker News] 抓取失败: {e}")
    return items


def fetch_reddit_arctic_shift(sub, seen_set):
    after_ts = int(time.time()) - 7 * 86400
    url = (
        f"https://arctic-shift.photon-reddit.com/api/posts/search"
        f"?subreddit={sub}&after={after_ts}&limit=25&sort=desc"
    )
    last_status, last_msg = 0, ""
    for attempt in range(3):
        resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=20)
        if resp.status_code == 200:
            posts = resp.json().get("data", [])
            items = []
            for d in posts:
                rid = d.get("id")
                if not rid:
                    continue
                pid = f"reddit_{rid}"
                if pid in seen_set:
                    continue
                title = d.get("title") or ""
                selftext = d.get("selftext") or ""
                if selftext in ("[removed]", "[deleted]"):
                    selftext = ""
                pre_score, sig_hits = score_en_pain_signal(title, selftext)
                if pre_score >= MIN_PRE_SIGNAL:
                    permalink = d.get("permalink") or f"/r/{sub}/comments/{rid}/"
                    items.append({
                        "id": pid,
                        "source": f"r/{sub}",
                        "title": title,
                        "content": selftext[:900],
                        "url": f"https://www.reddit.com{permalink}",
                        "pre_signal": pre_score,
                        "signal_hits": sig_hits,
                    })
            return (items, len(posts)), 200
        last_status, last_msg = resp.status_code, resp.text[:120]
        if resp.status_code in (422, 429, 500, 502, 503, 504) and attempt < 2:
            time.sleep(2.5 * (attempt + 1))
            continue
        break
    return last_msg, last_status


def fetch_reddit_rss(sub, seen_set):
    url = f"https://www.reddit.com/r/{sub}/new.rss?limit=25"
    resp = requests.get(url, headers=REDDIT_RSS_HEADERS, timeout=15)
    if resp.status_code != 200:
        print(f"[Reddit r/{sub}] RSS 回退失败: HTTP {resp.status_code}")
        return [], 0

    root = ET.fromstring(resp.text)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = root.findall("atom:entry", ns)
    items = []
    for entry in entries:
        raw_id = entry.findtext("atom:id", default="", namespaces=ns)
        short_id = raw_id.split("_")[-1] if "_" in raw_id else raw_id.rsplit("/", 1)[-1]
        pid = f"reddit_{short_id}"
        if not short_id or pid in seen_set:
            continue
        title = entry.findtext("atom:title", default="", namespaces=ns)
        content = strip_html(entry.findtext("atom:content", default="", namespaces=ns))
        link_el = entry.find("atom:link", ns)
        link = link_el.attrib.get("href", "") if link_el is not None else ""
        pre_score, sig_hits = score_en_pain_signal(title, content)
        if pre_score >= MIN_PRE_SIGNAL:
            items.append({
                "id": pid,
                "source": f"r/{sub}",
                "title": title,
                "content": content[:900],
                "url": link,
                "pre_signal": pre_score,
                "signal_hits": sig_hits,
            })
    return items, len(entries)


def fetch_reddit(seen_set):
    items = []
    for sub in SUBREDDITS:
        try:
            res, status = fetch_reddit_arctic_shift(sub, seen_set)
            if status == 200 and isinstance(res, tuple):
                sub_items, total = res
                print(f"[Reddit r/{sub}] 镜像扫描 {total} 条，预筛达标 {len(sub_items)} 条")
                items.extend(sub_items)
            else:
                print(f"[Reddit r/{sub}] 镜像返回 HTTP {status} ({res})，尝试回退 RSS...")
                sub_items, total = fetch_reddit_rss(sub, seen_set)
                if total > 0:
                    print(f"[Reddit r/{sub}] RSS 扫描 {total} 条，预筛达标 {len(sub_items)} 条")
                items.extend(sub_items)
            time.sleep(1.5)
        except Exception as e:
            print(f"[Reddit r/{sub}] 抓取失败: {e}")
    return items


def fetch_v2ex(seen_set):
    items = []
    try:
        resp = requests.get("https://www.v2ex.com/api/topics/latest.json", headers=DEFAULT_HEADERS, timeout=15)
        if resp.status_code != 200:
            print(f"[V2EX] 请求失败: HTTP {resp.status_code}")
            return items
        topics = resp.json()
        for d in topics:
            pid = f"v2ex_{d['id']}"
            if pid in seen_set:
                continue
            title = d.get("title", "")
            content = d.get("content", "")
            pre_score, sig_hits = score_zh_pain_signal(title, content)
            if pre_score >= MIN_PRE_SIGNAL:
                items.append({
                    "id": pid,
                    "source": "V2EX",
                    "title": title,
                    "content": content[:900],
                    "url": d.get("url", ""),
                    "pre_signal": pre_score,
                    "signal_hits": sig_hits,
                })
        print(f"[V2EX] 扫描 {len(topics)} 条，预筛达标 {len(items)} 条")
    except Exception as e:
        print(f"[V2EX] 抓取失败: {e}")
    return items


# ================= Agent 并发精评与输出 =================

def evaluate_with_agent(item):
    system_prompt = """你是专为国内小红书/独立开发者选品的商业变现专家。请严格评估以下帖子是否包含“能由个人开发者快速做成微产品、无需定制即可复制卖给国内用户的真实痛点”。

【一票否决项（命中任意一条直接打 0~3 分，绝不放行）】：
1. 目标用户是程序员、运维、学术/科研人员（付费意愿极低，偏爱开源免费）。
2. 强绑定海外特定地区或海外专属软件（如 QuickBooks、荷兰市场、美国报税等），无法平移到国内。
3. 直接把文字/图片丢给免费豆包、DeepSeek 就能解决的纯对话需求。
4. 已经被大厂免费做烂的通用工具（如基础 OCR、通用翻译、普通记账、通用看图）。
5. 需要重度定制、多角色审批、金融牌照/跨境结汇通道、对接大型企业 ERP / 金融风控 / 复杂决策系统的重型项目（个人无法承接且无法标准复制）。
6. 纯广告贴、软文推广、行业情绪吐槽、或无明确操作流程的泛泛咨询。

【高分标准（7~10 分必须同时满足，8~10 分代表极强变现潜力）】：
1. 目标用户是离钱近的“非技术人群”：电商卖家、外贸跟单/SOHO、自媒体博主、小微财务、行政、小老板。
2. 痛点足够“脏”和“繁琐”：涉及批量处理、网页抓取、数据清洗/对账、模板化排版出图/PDF、或定时监控预警。
3. 单人快做且可标准复制：1 个人 3~14 天能做出独立可用的极简 MVP（网页工具/浏览器插件/轻量桌面 exe），无需按客户定制即可直接卖给 1000+ 同类用户。
4. 视觉对比极强：能在小红书用 1 张前后对比图或 15 秒录屏讲清楚“用之前多痛苦 → 用之后多爽”。

严格输出 JSON（不要包含 markdown 标记）：
{
  "score": 8,
  "target_user": "精准付费人群（15字以内）",
  "pain_frequency": "高频(每天/每周) 或 中频(每月) 或 低频",
  "build_days": "个人MVP预计开发天数，如 5~7天",
  "pain_summary": "一句话概括核心痛点（中文）",
  "domestic_mapping": "国内/小红书具体落地的售卖场景与15秒对比录屏创意",
  "why_not_free_ai": "为什么免费豆包/现有大软件替代不了",
  "mvp_idea": "极简 MVP 形态（插件/网页批处理/桌面小工具）及国内阶梯定价建议"
}"""

    user_prompt = (
        f"来源：{item['source']}\n"
        f"标题：{item['title']}\n"
        f"正文与回复：{item['content'] or '(无正文，仅标题)'}"
    )
    try:
        resp = requests.post(
            f"{LLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"},
            json={
                "model": LLM_MODEL,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            timeout=35,
        )
        if resp.status_code != 200:
            print(f"[Agent HTTP {resp.status_code}] {item['title'][:25]}: {resp.text[:200]}")
            return None
        content = resp.json()["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
        return json.loads(content)
    except Exception as e:
        print(f"[Agent 评分失败] {item['title'][:25]}: {e}")
        return None


def push_feishu(md_text):
    if not FEISHU_WEBHOOK:
        return
    try:
        resp = requests.post(FEISHU_WEBHOOK, json={"msg_type": "text", "content": {"text": md_text}}, timeout=10)
        if resp.status_code != 200:
            print(f"[飞书推送失败] HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        print(f"[飞书推送异常] {e}")


def main():
    t0 = time.time()
    seen_list = load_seen()
    seen_set = set(seen_list)

    raw_candidates = []
    if ENABLE_CN:
        raw_candidates += fetch_wearesellers(seen_set)
        raw_candidates += fetch_fob(seen_set)
        raw_candidates += fetch_appinn(seen_set)
    if ENABLE_REDDIT:
        raw_candidates += fetch_reddit(seen_set)
    if ENABLE_HN:
        raw_candidates += fetch_hacker_news(seen_set)
    if ENABLE_V2EX:
        raw_candidates += fetch_v2ex(seen_set)

    candidates = dedupe_candidates(raw_candidates)
    dropped_dups = len(raw_candidates) - len(candidates)
    print(
        f"\n预筛汇总：共入选 {len(candidates)} 条候选（相似度去重 {dropped_dups} 条，"
        f"并发={MAX_WORKERS}，阈值 >= {MIN_SCORE} 分），开始 Agent 精评..."
    )

    high_value = []
    completed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_map = {executor.submit(evaluate_with_agent, item): item for item in candidates}
        for future in as_completed(future_map):
            item = future_map[future]
            completed += 1
            result = future.result()
            if not result:
                continue
            seen_list.append(item["id"])
            score = result.get("score", 0)
            summary = result.get("pain_summary", "")
            tag = "★命中" if score >= MIN_SCORE else "跳过"
            hits_str = "/".join(item.get("signal_hits") or [])
            print(
                f"  ({completed}/{len(candidates)}) [{score}分 {tag} | 预分{item.get('pre_signal', 0)}:{hits_str}] "
                f"[{item['source']}] {summary}"
            )
            print(f"      原帖: {item['title'][:75]}")
            if score >= MIN_SCORE:
                item["analysis"] = result
                high_value.append(item)

    save_seen(seen_list)
    elapsed = time.time() - t0

    if not high_value:
        print(f"\n本次无 >= {MIN_SCORE} 分的高价值需求（总耗时 {elapsed:.1f}s）。")
        return

    high_value.sort(key=lambda x: (x["analysis"]["score"], x.get("pre_signal", 0)), reverse=True)
    pool_added = append_demands_pool(high_value)

    today = datetime.now().strftime("%Y-%m-%d")
    now_hm = datetime.now().strftime("%H:%M")
    filename = os.path.join(BASE_DIR, f"radar_{today}.md")
    is_append = os.path.exists(filename)
    header = f"\n\n---\n\n# 追加扫描 ({today} {now_hm})\n" if is_append else f"# 痛点与需求雷达简报 ({today})\n"
    lines = [header]
    for idx, h in enumerate(high_value, 1):
        a = h["analysis"]
        lines.append(
            f"## {idx}. [{a['score']}分] {a['pain_summary']}\n"
            f"- **来源**：{h['source']} | [原帖链接]({h['url']})\n"
            f"- **精准人群**：{a.get('target_user', '未提供')} | **频次**：{a.get('pain_frequency', '未知')} | **预计MVP周期**：{a.get('build_days', '1~2周')}\n"
            f"- **国内/小红书落地场景**：{a.get('domestic_mapping', '未提供')}\n"
            f"- **为什么豆包/大软件替代不了**：{a['why_not_free_ai']}\n"
            f"- **极简 MVP 与定价建议**：{a['mvp_idea']}\n"
        )

    report_md = "\n".join(lines)
    with open(filename, "a" if is_append else "w", encoding="utf-8") as f:
        f.write(report_md)
    action = "追加至" if is_append else "已生成"
    print(
        f"\n简报{action}：{filename}（本次命中 {len(high_value)} 条，"
        f"需求库新增 {pool_added} 条，总耗时 {elapsed:.1f}s）"
    )
    push_feishu(report_md)


if __name__ == "__main__":
    main()
