import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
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
MIN_SCORE = int(os.getenv("MIN_SCORE", "7"))  # 只保留 >= MIN_SCORE 的硬核需求
IGNORE_SEEN = os.getenv("IGNORE_SEEN", "0") == "1"  # 设为 1 可忽略历史去重，便于调试

# 数据源开关（默认主抓国内本土实战源；如需兼顾海外可把 ENABLE_REDDIT 设为 1）
ENABLE_CN = os.getenv("ENABLE_CN", "1") == "1"
ENABLE_REDDIT = os.getenv("ENABLE_REDDIT", "0") == "1"
ENABLE_HN = os.getenv("ENABLE_HN", "0") == "1"
ENABLE_V2EX = os.getenv("ENABLE_V2EX", "0") == "1"

# 监控的海外 Subreddit（当 ENABLE_REDDIT=1 时启用）
SUBREDDITS = [
    # 电商单点工具池
    "FulfillmentByAmazon", "ecommerce", "shopify", "dropship", "EtsySellers",
    # 零门槛表格 / 单据 / 流程自动化池
    "excel", "googlesheets", "n8n", "zapier",
    # 自媒体批处理池
    "socialmediamarketing",
]

# 福步外贸监控板块（2: 出口交流）
FOB_FORUMS = [("2", "福步外贸·出口交流")]

# 粗筛关键词（降低 Token 消耗）
EN_KEYWORDS = [
    "tool", "automate", "automation", "manual", "tedious", "pay for",
    "looking for", "is there a", "workflow", "scrape", "scraper",
    "alternative", "plugin", "extension", "batch", "bulk", "monitor",
    "sync", "repetitive",
]
ZH_KEYWORDS = [
    "工具", "软件", "插件", "脚本", "自动", "批量", "手动", "效率", "痛点",
    "求推荐", "有没有", "怎么解决", "表格", "Excel", "PDF", "核算", "对账",
    "爬虫", "抓取", "监控", "模板", "整理", "重命名", "ERP", "选品",
    "报价", "开发客户", "运费", "退货", "库存", "主图", "合规", "客服",
    "AI", "工作流", "n8n",
]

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
    deduped = list(dict.fromkeys(seen_list))[-2000:]  # 按插入顺序保留最近 2000 条防膨胀
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(deduped, f, ensure_ascii=False)


def strip_html(raw_html):
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def match_zh_keywords(text):
    lower = text.lower()
    return any(kw.lower() in lower for kw in ZH_KEYWORDS)


# ================= 国内本土数据源 =================

def fetch_wearesellers(seen_set, max_items=15):
    """知无不言：国内最大跨境电商卖家实操问答社区。"""
    items = []
    try:
        resp = requests.get("https://www.wearesellers.com/explore/sort_type-new", headers=DEFAULT_HEADERS, timeout=15)
        if resp.status_code != 200:
            print(f"[知无不言] 请求失败: HTTP {resp.status_code}")
            return items
        resp.encoding = "utf-8"
        matches = re.findall(
            r'href="(https?://www\.wearesellers\.com/question/(\d+)|/question/(\d+))"[^>]*>(.*?)</a>',
            resp.text,
            re.S,
        )
        local_seen = set()
        raw_list = []
        for href, id1, id2, txt in matches:
            qid = id1 or id2
            title = strip_html(txt)
            if not qid or len(title) < 6 or qid in local_seen:
                continue
            # 过滤明显官方活动/大课/沙龙公告
            if any(skip in title for skip in ("同城会", "报名沙龙", "年度大课", "研习会", "峰会门票")):
                continue
            local_seen.add(qid)
            url = href if href.startswith("http") else f"https://www.wearesellers.com{href}"
            raw_list.append((qid, title, url))

        matched = []
        for qid, title, url in raw_list:
            pid = f"ws_{qid}"
            if pid in seen_set:
                continue
            if match_zh_keywords(title):
                matched.append((pid, qid, title, url))
            if len(matched) >= max_items:
                break

        for pid, qid, title, url in matched:
            content = ""
            try:
                dr = requests.get(url, headers=DEFAULT_HEADERS, timeout=12)
                if dr.status_code == 200:
                    dr.encoding = "utf-8"
                    m = re.search(r'<div[^>]+class="[^"]*markitup-box[^"]*"[^>]*>(.*?)</div>', dr.text, re.S)
                    if m:
                        content = strip_html(m.group(1))[:600]
                time.sleep(0.4)
            except Exception:
                pass
            items.append({
                "id": pid,
                "source": "知无不言",
                "title": title,
                "content": content,
                "url": url,
            })
        print(f"[知无不言] 获取 {len(raw_list)} 条问题，粗筛命中 {len(items)} 条")
    except Exception as e:
        print(f"[知无不言] 抓取失败: {e}")
    return items


def fetch_appinn(seen_set, max_items=15):
    """小众软件「问题求助」板块：官方 Discourse JSON 接口，国内找工具/求自动化需求集中地。"""
    items = []
    total_topics = 0
    try:
        for page in range(2):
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
                if not match_zh_keywords(title):
                    continue
                content = strip_html(t.get("excerpt") or "")
                if len(content) < 40:
                    try:
                        dr = requests.get(f"https://meta.appinn.net/t/{tid}.json", headers=DEFAULT_HEADERS, timeout=12)
                        if dr.status_code == 200:
                            posts = dr.json().get("post_stream", {}).get("posts", [])
                            if posts:
                                content = strip_html(posts[0].get("cooked") or "")[:600]
                        time.sleep(0.3)
                    except Exception:
                        pass
                items.append({
                    "id": pid,
                    "source": "小众软件·求工具",
                    "title": title,
                    "content": content[:600],
                    "url": f"https://meta.appinn.net/t/topic/{tid}",
                })
                if len(items) >= max_items:
                    break
            if len(items) >= max_items:
                break
        print(f"[小众软件·求工具] 获取 {total_topics} 条求助帖，粗筛命中 {len(items)} 条")
    except Exception as e:
        print(f"[小众软件·求工具] 抓取失败: {e}")
    return items


def fetch_fob(seen_set, max_items=12):
    """福步外贸论坛：国内传统外贸业务员与外贸小老板实操痛点。"""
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
            raw_list = []
            for tid, txt in matches:
                title = strip_html(txt)
                if not title or re.match(r"^\d{4}-\d{1,2}-\d{1,2}", title) or len(title) < 6 or tid in local_seen:
                    continue
                if any(skip in title for skip in ("版规", "活动集合", "整理福步")):
                    continue
                local_seen.add(tid)
                raw_list.append((tid, title, f"https://bbs.fobshanghai.com/thread-{tid}-1-1.html"))

            sub_items = []
            for tid, title, turl in raw_list:
                pid = f"fob_{tid}"
                if pid in seen_set:
                    continue
                if not match_zh_keywords(title):
                    continue
                content = ""
                try:
                    dr = requests.get(turl, headers=DEFAULT_HEADERS, timeout=12)
                    if dr.status_code == 200:
                        dr.encoding = "gbk"
                        m = re.search(r'<div[^>]+class="t_msgfont"[^>]*>(.*?)</div>', dr.text, re.S)
                        if m:
                            content = strip_html(m.group(1))[:600]
                    time.sleep(0.4)
                except Exception:
                    pass
                sub_items.append({
                    "id": pid,
                    "source": label,
                    "title": title,
                    "content": content,
                    "url": turl,
                })
                if len(sub_items) >= max_items:
                    break
            print(f"[{label}] 获取 {len(raw_list)} 条帖子，粗筛命中 {len(sub_items)} 条")
            items.extend(sub_items)
        except Exception as e:
            print(f"[{label}] 抓取失败: {e}")
    return items


# ================= 海外与可选数据源 =================

def fetch_hacker_news(seen_set):
    """通过 Hacker News Algolia 公开 API 抓取最新 Ask HN 求助/需求帖。"""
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
            text = f"{title} {content}".lower()
            if any(kw in text for kw in EN_KEYWORDS):
                items.append({
                    "id": pid,
                    "source": "Ask HN",
                    "title": title,
                    "content": content[:600],
                    "url": f"https://news.ycombinator.com/item?id={oid}",
                })
        print(f"[Hacker News] 获取 {len(hits)} 条 Ask HN，粗筛命中 {len(items)} 条")
    except Exception as e:
        print(f"[Hacker News] 抓取失败: {e}")
    return items


def fetch_reddit_arctic_shift(sub, seen_set):
    """通过 Arctic Shift 公开镜像获取 Subreddit 近 7 天最新帖子，带超时退避重试。"""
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
                text = f"{title} {selftext}".lower()
                if any(kw in text for kw in EN_KEYWORDS):
                    permalink = d.get("permalink") or f"/r/{sub}/comments/{rid}/"
                    items.append({
                        "id": pid,
                        "source": f"r/{sub}",
                        "title": title,
                        "content": selftext[:600],
                        "url": f"https://www.reddit.com{permalink}",
                    })
            return (items, len(posts)), 200
        last_status, last_msg = resp.status_code, resp.text[:120]
        if resp.status_code in (422, 429, 500, 502, 503, 504) and attempt < 2:
            time.sleep(2.5 * (attempt + 1))
            continue
        break
    return last_msg, last_status


def fetch_reddit_rss(sub, seen_set):
    """回退方案：抓取 Reddit 官方 /new.rss Atom 订阅源。"""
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
        text = f"{title} {content}".lower()
        if any(kw in text for kw in EN_KEYWORDS):
            items.append({
                "id": pid,
                "source": f"r/{sub}",
                "title": title,
                "content": content[:600],
                "url": link,
            })
    return items, len(entries)


def fetch_reddit(seen_set):
    items = []
    for sub in SUBREDDITS:
        try:
            res, status = fetch_reddit_arctic_shift(sub, seen_set)
            if status == 200 and isinstance(res, tuple):
                sub_items, total = res
                print(f"[Reddit r/{sub}] 镜像获取 {total} 条，粗筛命中 {len(sub_items)} 条")
                items.extend(sub_items)
            else:
                print(f"[Reddit r/{sub}] 镜像返回 HTTP {status} ({res})，尝试回退 RSS...")
                sub_items, total = fetch_reddit_rss(sub, seen_set)
                if total > 0:
                    print(f"[Reddit r/{sub}] RSS 获取 {total} 条，粗筛命中 {len(sub_items)} 条")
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
            text = f"{d.get('title', '')} {d.get('content', '')}"
            if match_zh_keywords(text):
                items.append({
                    "id": pid,
                    "source": "V2EX",
                    "title": d.get("title", ""),
                    "content": d.get("content", "")[:600],
                    "url": d.get("url", ""),
                })
        print(f"[V2EX] 获取 {len(topics)} 条，粗筛命中 {len(items)} 条")
    except Exception as e:
        print(f"[V2EX] 抓取失败: {e}")
    return items


# ================= Agent 评分与输出 =================

def evaluate_with_agent(item):
    system_prompt = """你是专为国内小红书/独立开发者选品的商业变现专家。请评估以下帖子是否包含“能快速做成微产品并卖给国内用户的真实痛点”。

【一票否决项（命中任意一条直接打 0~3 分，绝不放行）】：
1. 目标用户是程序员、运维、学术/科研人员（付费意愿极低，偏爱开源免费）。
2. 强绑定海外特定地区或海外专属软件（如 QuickBooks、荷兰市场、美国报税等），无法平移到国内。
3. 直接把文字/图片丢给免费豆包、DeepSeek 就能解决的纯对话需求。
4. 已经被大厂免费做烂的通用工具（如基础 OCR、通用翻译、普通记账）。
5. 需要重度定制、多角色审批、对接大型企业 ERP / 金融风控 / 复杂决策系统的重型项目（个人无法承接且无法标准复制）。

【高分标准（8~10 分必须同时满足）】：
1. 目标用户是离钱近的“非技术人群”：电商卖家、自媒体博主、小老板、外贸跟单、小微财务、行政等。
2. 痛点足够“脏”和“繁琐”：涉及批量处理、网页抓取、数据清洗/对账、模板化排版出图/PDF、或定时监控。
3. 单人快做且可标准复制：1 个人 1~2 周能做出独立可用的极简 MVP，无需按客户定制即可直接复制卖给 1000+ 同类用户。
4. 视觉对比极强：能在小红书用 1 张图或 15 秒录屏讲清楚“用之前多痛苦 → 用之后多爽”。

严格输出 JSON：
{
  "score": 8,
  "pain_summary": "一句话概括核心痛点（中文）",
  "domestic_mapping": "如何平移成国内/小红书可卖的场景",
  "why_not_free_ai": "为什么免费豆包替代不了",
  "mvp_idea": "极简 MVP 形态（插件/渲染器/自动化脚本）及国内定价建议"
}"""

    user_prompt = f"来源：{item['source']}\n标题：{item['title']}\n内容：{item['content']}"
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
            timeout=30,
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
    seen_list = load_seen()
    seen_set = set(seen_list)
    candidates = []
    if ENABLE_CN:
        candidates += fetch_wearesellers(seen_set)
        candidates += fetch_appinn(seen_set)
        candidates += fetch_fob(seen_set)
    if ENABLE_REDDIT:
        candidates += fetch_reddit(seen_set)
    if ENABLE_HN:
        candidates += fetch_hacker_news(seen_set)
    if ENABLE_V2EX:
        candidates += fetch_v2ex(seen_set)
    print(f"\n本次共粗筛出 {len(candidates)} 条候选帖子（阈值 >= {MIN_SCORE} 分），开始 Agent 打分...")

    high_value = []
    for idx, item in enumerate(candidates, 1):
        result = evaluate_with_agent(item)
        if not result:
            continue
        seen_list.append(item["id"])
        score = result.get("score", 0)
        summary = result.get("pain_summary", "")
        tag = "★命中" if score >= MIN_SCORE else "跳过"
        print(f"  ({idx}/{len(candidates)}) [{score}分 {tag}] [{item['source']}] {summary}")
        print(f"      原帖: {item['title'][:75]}")
        if score >= MIN_SCORE:
            item["analysis"] = result
            high_value.append(item)

    save_seen(seen_list)

    if not high_value:
        print(f"\n今日无 >= {MIN_SCORE} 分的高价值需求。")
        return

    today = datetime.now().strftime("%Y-%m-%d")
    now_hm = datetime.now().strftime("%H:%M")
    filename = os.path.join(BASE_DIR, f"radar_{today}.md")
    is_append = os.path.exists(filename)
    header = f"\n\n---\n\n# 追加扫描 ({today} {now_hm})\n" if is_append else f"# 痛点与需求雷达简报 ({today})\n"
    lines = [header]
    for idx, h in enumerate(sorted(high_value, key=lambda x: x["analysis"]["score"], reverse=True), 1):
        a = h["analysis"]
        lines.append(
            f"## {idx}. [{a['score']}分] {a['pain_summary']}\n"
            f"- **来源**：{h['source']} | [原帖链接]({h['url']})\n"
            f"- **国内/小红书平移场景**：{a.get('domestic_mapping', '未提供')}\n"
            f"- **为什么豆包替代不了**：{a['why_not_free_ai']}\n"
            f"- **MVP 切入建议**：{a['mvp_idea']}\n"
        )

    report_md = "\n".join(lines)
    with open(filename, "a" if is_append else "w", encoding="utf-8") as f:
        f.write(report_md)
    action = "追加至" if is_append else "已生成"
    print(f"\n简报{action}：{filename}（本次新增 {len(high_value)} 条高价值需求）")
    push_feishu(report_md)


if __name__ == "__main__":
    main()
