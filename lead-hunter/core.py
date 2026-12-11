import html
import json
import os
import re
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WORKSPACE_DIR = os.path.dirname(BASE_DIR)
DEMAND_POOL_PATH = os.path.join(WORKSPACE_DIR, "demand-radar", "demands_pool.jsonl")
CAMPAIGNS_PATH = os.path.join(BASE_DIR, "campaigns.json")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
SEEN_LEADS_PATH = os.path.join(BASE_DIR, "seen_leads.json")


def load_dotenv(env_path):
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


# 优先加载本目录 .env，未配置时自动复用同工作区 demand-radar/.env
load_dotenv(os.path.join(BASE_DIR, ".env"))
load_dotenv(os.path.join(WORKSPACE_DIR, "demand-radar", ".env"))

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
FEISHU_WEBHOOK = os.getenv("FEISHU_WEBHOOK", "")

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def strip_html(raw_html):
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def load_demand_pool():
    if not os.path.exists(DEMAND_POOL_PATH):
        return []
    items = []
    with open(DEMAND_POOL_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except Exception:
                pass
    items.sort(key=lambda x: (x.get("score", 0), x.get("date", "")), reverse=True)
    return items


def load_campaigns():
    if not os.path.exists(CAMPAIGNS_PATH):
        return {"active_campaign": "", "campaigns": []}
    with open(CAMPAIGNS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_campaigns(data):
    with open(CAMPAIGNS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_campaign(campaign_id=None):
    data = load_campaigns()
    target_id = campaign_id or data.get("active_campaign")
    for c in data.get("campaigns", []):
        if c.get("id") == target_id:
            return c
    if data.get("campaigns"):
        return data["campaigns"][0]
    return None


def call_llm(system_prompt, user_prompt, expect_json=False, temperature=0.5, timeout=60):
    if not LLM_API_KEY or "替换成你的" in LLM_API_KEY:
        raise RuntimeError("未检测到有效的 LLM_API_KEY，请在 lead-hunter/.env 或 demand-radar/.env 中配置。")
    payload = {
        "model": LLM_MODEL,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if expect_json:
        payload["response_format"] = {"type": "json_object"}

    resp = requests.post(
        f"{LLM_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"},
        json=payload,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"LLM API 返回 HTTP {resp.status_code}: {resp.text[:250]}")
    content = resp.json()["choices"][0]["message"]["content"].strip()
    if expect_json:
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
        return json.loads(content)
    return content


def push_feishu(md_text):
    if not FEISHU_WEBHOOK:
        return
    try:
        resp = requests.post(FEISHU_WEBHOOK, json={"msg_type": "text", "content": {"text": md_text}}, timeout=10)
        if resp.status_code != 200:
            print(f"[飞书推送失败] HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        print(f"[飞书推送异常] {e}")
