import os
import re
from datetime import datetime
from core import OUTPUT_DIR, call_llm


CONTENT_SYSTEM_PROMPT = """你是顶级国内小红书商业化增长专家 + 独立开发者冷启动顾问。
你的核心原则：
1. 绝对禁止用程序员腔调（禁止出现“我用Python/AI/React开发了”“底层架构”“效率赋能”等词），必须完全站在目标付费用户的真实痛感说话（早下班、少赔钱、不加班、不出错）。
2. 所有文案必须具体、口语化、有真实细节和强前后视觉对比，能直接复制发布。
3. 论坛/社群引流话术必须彻底去硬广味，以“踩过坑的同行顺手分享免费小工具”切入，避免被删帖封号。

请严格输出 JSON（不要包含 markdown 标记）：
{
  "positioning_hook": "一句话价值主张（不超过20字，主打省时/防赔钱）",
  "cover_copy": {
    "main_title": "封面主大字（8~14字，强冲击）",
    "sub_title": "封面副标（对比数据，如 2小时→3秒）",
    "visual_layout": "封面左右对比图怎么截、怎么排版最吸睛"
  },
  "xhs_posts": [
    {
      "angle": "切入角度（如：血泪避坑/早下班爽感/同行实测）",
      "title": "小红书爆款标题（20字内，带情绪或数字）",
      "video_script_15s": [
        "0-3秒（痛点暴击画面+口播/字幕）",
        "3-12秒（真操作对比录屏画面+字幕）",
        "12-15秒（结果展示+引导互动钩子）"
      ],
      "body": "可直接发布的小红书正文（分段清晰、口语化、150~260字）",
      "tags": ["#标签1", "#标签2", "#标签3", "#标签4", "#标签5"],
      "pinned_comment": "首评置顶自问自答话术（自然引导评论扣1或领免费版）"
    }
  ],
  "forum_replies": [
    {
      "style": "风格名称（如：同行共鸣型 / 避坑清单+顺手工具型 / 免费内测征集型）",
      "applicable_scene": "适合回复什么类型的论坛帖子",
      "draft": "可直接微调发送的回复草稿（真诚、无硬广感、自然带出免费工具和反馈收集）"
    }
  ],
  "private_conversion": {
    "welcome_msg": "陌生人加微信/进群后的第一句欢迎语（低压力、立刻交付价值）",
    "free_to_paid_msg": "用户试用免费版后，自然引导转化为 19.9~99 元付费版的话术"
  },
  "validation_checklist": [
    "上线写完整版代码前，用这套素材验证获客是否跑通的 3 个硬指标"
  ]
}"""


def slugify(text):
    cleaned = re.sub(r"[^\w\u4e00-\u9fa5-]+", "_", (text or "campaign").strip())
    return cleaned[:24].strip("_") or "campaign"


def generate_acquisition_kit(brief, slug_hint="campaign"):
    """根据战役配置或需求库条目，生成可直接落地的「小红书+论坛+私域」获客素材包。"""
    user_prompt = (
        f"产品/验证方向：{brief['name']}\n"
        f"精准付费人群：{brief['target_user']}\n"
        f"核心业务痛点：{brief['pain']}\n"
        f"极简工具方案：{brief['solution_demo']}\n"
        f"引流与转化钩子：{brief['cta']}\n\n"
        f"请输出 3 套不同角度的小红书笔记+15秒对比录屏脚本、3 套论坛自然引流回复模板、私域转化话术及冷启动验证清单。"
    )
    data = call_llm(CONTENT_SYSTEM_PROMPT, user_prompt, expect_json=True, temperature=0.65, timeout=90)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    filename = os.path.join(OUTPUT_DIR, f"kit_{slugify(slug_hint)}_{today}.md")

    cover = data.get("cover_copy", {})
    lines = [
        f"# 获客引流实战包：{brief['name']} ({today})\n",
        f"> **一句话钩子**：{data.get('positioning_hook', '')}\n",
        f"- **目标人群**：{brief['target_user']}",
        f"- **核心痛点**：{brief['pain']}",
        f"- **工具钩子**：{brief['solution_demo']}\n",
        "---\n",
        "## 一、小红书封面视觉方案",
        f"- **主大字**：`{cover.get('main_title', '')}`",
        f"- **对比副标**：`{cover.get('sub_title', '')}`",
        f"- **画面排版**：{cover.get('visual_layout', '')}\n",
        "---\n",
        "## 二、小红书 3 套爆款笔记 + 15 秒对比录屏脚本",
    ]

    for idx, p in enumerate(data.get("xhs_posts", []), 1):
        lines.append(f"\n### 方案 {idx}｜{p.get('angle', '')}")
        lines.append(f"**标题**：{p.get('title', '')}\n")
        lines.append("**15 秒对比录屏分镜**：")
        for step in p.get("video_script_15s", []):
            lines.append(f"- {step}")
        lines.append("\n**正文文案**：\n")
        lines.append(p.get("body", ""))
        tags = " ".join(p.get("tags", []))
        lines.append(f"\n**标签**：{tags}")
        lines.append(f"\n**首评置顶话术**：{p.get('pinned_comment', '')}\n")

    lines.append("---\n")
    lines.append("## 三、论坛/社群零硬广截流话术（知无不言 / 福步 / 小众软件）")
    for idx, r in enumerate(data.get("forum_replies", []), 1):
        lines.append(f"\n### 模板 {idx}｜{r.get('style', '')}")
        lines.append(f"- **适用场景**：{r.get('applicable_scene', '')}")
        lines.append(f"- **回复草稿**：\n\n> {r.get('draft', '')}\n")

    priv = data.get("private_conversion", {})
    lines.append("---\n")
    lines.append("## 四、私域承接 & 首批付费转化话术")
    lines.append(f"- **加微信/进群欢迎语**：\n\n> {priv.get('welcome_msg', '')}\n")
    lines.append(f"- **免费转付费自然话术**：\n\n> {priv.get('free_to_paid_msg', '')}\n")

    lines.append("---\n")
    lines.append("## 五、冷启动获客验证硬指标（先跑通这些，再写重功能）")
    for chk in data.get("validation_checklist", []):
        lines.append(f"- [ ] {chk}")

    md_text = "\n".join(lines) + "\n"
    with open(filename, "w", encoding="utf-8") as f:
        f.write(md_text)
    return filename, data
