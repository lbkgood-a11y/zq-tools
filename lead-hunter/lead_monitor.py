import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import requests

from core import (
    DEFAULT_HEADERS,
    OUTPUT_DIR,
    SEEN_LEADS_PATH,
    call_llm,
    push_feishu,
    strip_html,
)

FOB_SOURCE_MAP = {
    "fob_export": ("2", "福步·出口交流"),
    "fob_docs": ("5", "福步·单证"),
    "fob_finance": ("12", "福步·外贸财务"),
    "fob_software": ("63", "福步·外贸软件"),
    "fob_ai": ("150", "福步·AI外贸应用"),
    "fob_mail": ("214", "福步·邮件群发"),
}

LEAD_EVAL_PROMPT = """你是一位精通社区增长与精准获客的独立开发者顾问。
你的任务：判断一条社区求助帖的发帖人，是否是当前微工具的「精准潜在客户（高转化线索）」，并为其定制一条真诚、无硬广感、高回复率的回帖草稿。

【判断标准】：
- 8~10分：发帖人正在被我们的核心痛点折磨，回复能直接帮到他，极高概率点开试用。
- 5~7分：场景部分相关，可以作为同行交流切入顺带提供帮助。
- 0~4分：不相关、发帖人是在打广告/招聘/发新闻/讨论宏观政策，直接跳过。

【回帖草稿铁律】：
1. 必须先针对发帖人的具体细节给出 1~2 条真正有用的实操建议（先给价值）。
2. 禁止推销腔（严禁“我们公司推出”“欢迎购买”“震撼上线”），要用“我也踩过这个坑，顺手做了个本地免费小工具/自查表”的同行口吻。
3. 字数控制在 90~180 字，自然留一个可互动的钩子（例如“如果方便可以试试看，缺什么字段我顺手加上”）。

严格输出 JSON：
{
  "intent_score": 8,
  "match_reason": "一句话说明为什么发帖人是精准客户（或不匹配的原因）",
  "user_pain_detail": "发帖人当前卡住的具体环节",
  "reply_draft": "可直接微调发送的真诚回帖草稿（若 intent_score < 6 则留空字符串）"
}"""


def load_seen_leads(ignore_seen=False):
    if ignore_seen or not os.path.exists(SEEN_LEADS_PATH):
        return []
    with open(SEEN_LEADS_PATH, "r", encoding="utf-8") as f:
        return list(dict.fromkeys(json.load(f)))


def save_seen_leads(seen_list, ignore_seen=False):
    if ignore_seen:
        return
    deduped = list(dict.fromkeys(seen_list))[-3000:]
    with open(SEEN_LEADS_PATH, "w", encoding="utf-8") as f:
        json.dump(deduped, f, ensure_ascii=False)


def match_keywords(text, keywords):
    low = (text or "").lower()
    hits = [kw for kw in keywords if kw.lower() in low]
    return hits


def fetch_fob_leads(source_key, keywords, seen_set, max_items=6):
    fid, label = FOB_SOURCE_MAP[source_key]
    leads = []
    try:
        url = f"https://bbs.fobshanghai.com/forum-{fid}-1.html"
        resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=15)
        if resp.status_code != 200:
            print(f"[{label}] HTTP {resp.status_code}")
            return leads
        resp.encoding = "gbk"
        matches = re.findall(
            r'<a[^>]+href="(?:https://bbs\.fobshanghai\.com/)?thread-(\d+)-1-1\.html"[^>]*>(.*?)</a>',
            resp.text,
            re.S,
        )
        local_seen = set()
        candidates = []
        for tid, txt in matches:
            title = strip_html(txt)
            if not title or re.match(r"^\d{4}-\d{1,2}-\d{1,2}", title) or len(title) < 6 or tid in local_seen:
                continue
            local_seen.add(tid)
            lid = f"fob_{tid}"
            if lid in seen_set:
                continue
            hits = match_keywords(title, keywords)
            if hits:
                candidates.append((len(hits), hits, lid, title, f"https://bbs.fobshanghai.com/thread-{tid}-1-1.html"))

        candidates.sort(key=lambda x: x[0], reverse=True)
        for _, hits, lid, title, turl in candidates[: max_items * 3]:
            if len(leads) >= max_items:
                break
            content = ""
            try:
                dr = requests.get(turl, headers=DEFAULT_HEADERS, timeout=12)
                if dr.status_code == 200:
                    dr.encoding = "gbk"
                    msgs = re.findall(r'<div[^>]+class="t_msgfont"[^>]*>(.*?)</div>', dr.text, re.S)
                    if msgs:
                        body = strip_html(msgs[0])
                        if "归档内容" not in body and "需要登录" not in body:
                            content = body[:800]
                time.sleep(0.35)
            except Exception:
                pass
            # 跳过游客完全不可见正文的空壳帖
            if not content or len(content) < 20:
                continue
            leads.append({
                "id": lid,
                "source": label,
                "title": title,
                "content": content,
                "url": turl,
                "hits": hits,
            })
        print(f"[{label}] 扫描 {len(local_seen)} 条，命中精准线索候选 {len(leads)} 条")
    except Exception as e:
        print(f"[{label}] 扫描失败: {e}")
    return leads


def fetch_wearesellers_leads(keywords, seen_set, max_items=8):
    leads = []
    local_seen = set()
    candidates = []
    for tag, url in [
        ("unresponsive", "https://www.wearesellers.com/explore/sort_type-unresponsive"),
        ("new", "https://www.wearesellers.com/explore/sort_type-new"),
    ]:
        try:
            resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=15)
            if resp.status_code != 200:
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
                lid = f"ws_{qid}"
                if lid in seen_set:
                    continue
                hits = match_keywords(title, keywords)
                if hits:
                    qurl = href if href.startswith("http") else f"https://www.wearesellers.com{href}"
                    candidates.append((len(hits) + (1 if tag == "unresponsive" else 0), hits, lid, title, qurl))
        except Exception as e:
            print(f"[知无不言-{tag}] 扫描失败: {e}")

    candidates.sort(key=lambda x: x[0], reverse=True)
    for _, hits, lid, title, qurl in candidates[:max_items]:
        content = ""
        try:
            dr = requests.get(qurl, headers=DEFAULT_HEADERS, timeout=12)
            if dr.status_code == 200:
                dr.encoding = "utf-8"
                boxes = re.findall(r'<div[^>]+class="[^"]*markitup-box[^"]*"[^>]*>(.*?)</div>', dr.text, re.S)
                if boxes:
                    content = strip_html(boxes[0])[:800]
            time.sleep(0.35)
        except Exception:
            pass
        leads.append({
            "id": lid,
            "source": "知无不言",
            "title": title,
            "content": content,
            "url": qurl,
            "hits": hits,
        })
    print(f"[知无不言] 扫描 {len(local_seen)} 条，命中精准线索候选 {len(leads)} 条")
    return leads


def fetch_appinn_leads(keywords, seen_set, max_items=8):
    leads = []
    total = 0
    candidates = []
    try:
        for page in range(3):
            resp = requests.get(
                f"https://meta.appinn.net/c/wen-ti-qiu-zhu/7.json?page={page}",
                headers=DEFAULT_HEADERS,
                timeout=15,
            )
            if resp.status_code != 200:
                break
            topics = resp.json().get("topic_list", {}).get("topics", [])
            total += len(topics)
            for t in topics:
                tid = t.get("id")
                title = (t.get("title") or "").strip()
                if not tid or t.get("pinned") or not title:
                    continue
                lid = f"appinn_{tid}"
                if lid in seen_set:
                    continue
                excerpt = strip_html(t.get("excerpt") or "")
                hits = match_keywords(f"{title} {excerpt}", keywords)
                if hits:
                    candidates.append((len(hits), hits, lid, tid, title, excerpt))
    except Exception as e:
        print(f"[小众软件·求工具] 扫描失败: {e}")

    candidates.sort(key=lambda x: x[0], reverse=True)
    for _, hits, lid, tid, title, excerpt in candidates[:max_items]:
        content = excerpt
        try:
            dr = requests.get(f"https://meta.appinn.net/t/{tid}.json", headers=DEFAULT_HEADERS, timeout=12)
            if dr.status_code == 200:
                posts = dr.json().get("post_stream", {}).get("posts", [])
                if posts:
                    content = strip_html(posts[0].get("cooked") or "")[:800]
            time.sleep(0.3)
        except Exception:
            pass
        leads.append({
            "id": lid,
            "source": "小众软件·求工具",
            "title": title,
            "content": content,
            "url": f"https://meta.appinn.net/t/topic/{tid}",
            "hits": hits,
        })
    print(f"[小众软件·求工具] 扫描 {total} 条，命中精准线索候选 {len(leads)} 条")
    return leads


def evaluate_lead(campaign, lead):
    user_prompt = (
        f"【我方正在推广的微工具】\n"
        f"- 名称：{campaign['name']}\n"
        f"- 目标人群：{campaign['target_user']}\n"
        f"- 解决痛点：{campaign['pain']}\n"
        f"- 极简方案与钩子：{campaign['solution_demo']}（{campaign['cta']}）\n\n"
        f"【待评估的社区帖子】\n"
        f"- 来源：{lead['source']}\n"
        f"- 标题：{lead['title']}\n"
        f"- 正文：{lead['content'] or '(无正文)'}"
    )
    try:
        return call_llm(LEAD_EVAL_PROMPT, user_prompt, expect_json=True, temperature=0.4, timeout=40)
    except Exception as e:
        print(f"[线索评估失败] {lead['title'][:25]}: {e}")
        return None


def hunt_leads(campaign, min_intent=6, ignore_seen=False, max_workers=4):
    """围绕指定战役精准蹲守正在求助的潜在客户，并生成定制化自然回帖草稿。"""
    t0 = time.time()
    seen_list = load_seen_leads(ignore_seen=ignore_seen)
    seen_set = set(seen_list)
    keywords = campaign.get("keywords", [])
    sources = campaign.get("sources", ["fob_docs", "wearesellers", "appinn"])

    raw_leads = []
    for src in sources:
        if src in FOB_SOURCE_MAP:
            raw_leads += fetch_fob_leads(src, keywords, seen_set)
        elif src == "wearesellers":
            raw_leads += fetch_wearesellers_leads(keywords, seen_set)
        elif src == "appinn":
            raw_leads += fetch_appinn_leads(keywords, seen_set)

    # 去重
    uniq = {}
    for item in raw_leads:
        uniq[item["id"]] = item
    candidates = list(uniq.values())

    print(
        f"\n战役「{campaign['name']}」共发现 {len(candidates)} 条精准线索候选"
        f"（意向阈值 >= {min_intent} 分），开始生成定制引流回帖..."
    )

    hot_leads = []
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        fmap = {executor.submit(evaluate_lead, campaign, lead): lead for lead in candidates}
        for fut in as_completed(fmap):
            lead = fmap[fut]
            done += 1
            res = fut.result()
            if not res:
                continue
            seen_list.append(lead["id"])
            score = res.get("intent_score", 0)
            tag = "★精准客户" if score >= min_intent else "跳过"
            print(f"  ({done}/{len(candidates)}) [{score}分 {tag}] [{lead['source']}] {lead['title'][:60]}")
            if score >= min_intent:
                lead["eval"] = res
                hot_leads.append(lead)

    save_seen_leads(seen_list, ignore_seen=ignore_seen)
    elapsed = time.time() - t0

    if not hot_leads:
        print(f"\n本次未发现 >= {min_intent} 分的高意向客户（耗时 {elapsed:.1f}s）。")
        return None, []

    hot_leads.sort(key=lambda x: x["eval"]["intent_score"], reverse=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    now_hm = datetime.now().strftime("%H:%M")
    filename = os.path.join(OUTPUT_DIR, f"leads_{campaign['id']}_{today}.md")
    is_append = os.path.exists(filename)

    header = (
        f"\n\n---\n\n# 追加线索 ({today} {now_hm})\n"
        if is_append
        else f"# 精准客户截流清单：{campaign['name']} ({today})\n"
    )
    lines = [header]
    for idx, h in enumerate(hot_leads, 1):
        ev = h["eval"]
        lines.append(
            f"## {idx}. [意向 {ev['intent_score']}分] {h['title']}\n"
            f"- **来源**：{h['source']} | 命中词：`{' / '.join(h['hits'][:5])}` | [直达原帖去回复]({h['url']})\n"
            f"- **客户当前卡点**：{ev.get('user_pain_detail', '')}\n"
            f"- **匹配依据**：{ev.get('match_reason', '')}\n"
            f"- **推荐回帖草稿（可直接微调复制）**：\n\n> {ev.get('reply_draft', '')}\n"
        )

    md_text = "\n".join(lines)
    with open(filename, "a" if is_append else "w", encoding="utf-8") as f:
        f.write(md_text)
    print(f"\n精准客户清单已生成：{filename}（共 {len(hot_leads)} 条高意向线索，耗时 {elapsed:.1f}s）")
    push_feishu(md_text)
    return filename, hot_leads
