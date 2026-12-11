import argparse
import re
import sys

from content_gen import generate_acquisition_kit
from core import (
    call_llm,
    get_campaign,
    load_campaigns,
    load_demand_pool,
    save_campaigns,
)
from lead_monitor import hunt_leads


def cmd_pool(_args):
    items = load_demand_pool()
    if not items:
        print("需求库为空，请先运行 demand-radar/radar.py 沉淀 demands_pool.jsonl。")
        return
    print(f"共找到 {len(items)} 条已沉淀高分需求（来自 demand-radar/demands_pool.jsonl）：\n")
    for idx, it in enumerate(items, 1):
        print(
            f"  [{idx}] [{it.get('score')}分] [{it.get('source')}] {it.get('pain_summary')}\n"
            f"      人群: {it.get('target_user', '-')} | 预计MVP: {it.get('build_days', '-')} | 日期: {it.get('date', '-')}"
        )


def cmd_campaigns(_args):
    data = load_campaigns()
    active = data.get("active_campaign", "")
    print(f"当前激活战役：{active}\n")
    for c in data.get("campaigns", []):
        mark = "★" if c["id"] == active else " "
        print(f" {mark} [{c['id']}] {c['name']}")
        print(f"     人群：{c['target_user']}")
        print(f"     蹲守词：{' / '.join(c.get('keywords', [])[:8])}")
        print(f"     站点：{', '.join(c.get('sources', []))}\n")


def cmd_init_campaign(args):
    items = load_demand_pool()
    if not items or args.pool < 1 or args.pool > len(items):
        print(f"无效的需求编号：{args.pool}（当前共有 {len(items)} 条，请先运行 python cli.py pool 查看）")
        sys.exit(1)
    d = items[args.pool - 1]
    print(f"正在基于需求 [{args.pool}]「{d.get('pain_summary')}」生成获客战役配置...")

    prompt = (
        f"需求痛点：{d.get('pain_summary')}\n"
        f"精准人群：{d.get('target_user')}\n"
        f"国内场景：{d.get('domestic_mapping')}\n"
        f"MVP 思路：{d.get('mvp_idea')}\n\n"
        "请生成一份可直接用于精准线索监控的战役配置 JSON（不要包含 markdown）：\n"
        '{"id": "简短英文下划线id", "name": "极简工具名称", "target_user": "精准人群", '
        '"pain": "核心痛点一句话", "solution_demo": "3~7天可做的极简免费体验方案", '
        '"cta": "自然引流钩子", "keywords": ["10~14个精准中文长尾搜索词"], '
        '"sources": ["从 fob_docs, fob_export, fob_finance, fob_software, fob_ai, fob_mail, wearesellers, appinn 中选2~4个最精准的"]}'
    )
    cfg = call_llm("你是精益增长架构师，只输出严格 JSON。", prompt, expect_json=True, temperature=0.3)
    cfg["id"] = re.sub(r"[^a-zA-Z0-9_]+", "_", cfg.get("id", f"camp_{args.pool}")).strip("_").lower() or f"camp_{args.pool}"

    data = load_campaigns()
    data["campaigns"] = [c for c in data.get("campaigns", []) if c.get("id") != cfg["id"]]
    data["campaigns"].insert(0, cfg)
    data["active_campaign"] = cfg["id"]
    save_campaigns(data)
    print(f"已写入 campaigns.json 并设为当前激活战役：{cfg['id']} ({cfg['name']})")
    print(f"蹲守关键词：{' / '.join(cfg.get('keywords', []))}")


def cmd_gen(args):
    if args.pool:
        items = load_demand_pool()
        if not items or args.pool < 1 or args.pool > len(items):
            print(f"无效的需求编号：{args.pool}（当前共有 {len(items)} 条）")
            sys.exit(1)
        d = items[args.pool - 1]
        brief = {
            "name": d.get("pain_summary", "")[:24],
            "target_user": d.get("target_user", "中小卖家/业务员"),
            "pain": d.get("pain_summary", ""),
            "solution_demo": d.get("mvp_idea", ""),
            "cta": "评论区扣1免费体验网页版 + 进用户反馈群领取效率模板",
        }
        slug = f"pool_{args.pool}"
    else:
        camp = get_campaign(args.campaign)
        if not camp:
            print("未找到可用战役，请检查 campaigns.json。")
            sys.exit(1)
        brief = camp
        slug = camp["id"]

    print(f"正在为「{brief['name']}」生成全套引流获客素材包（小红书 + 论坛 + 私域）...")
    filepath, _ = generate_acquisition_kit(brief, slug_hint=slug)
    print(f"获客素材包已生成：{filepath}")


def cmd_hunt(args):
    camp = get_campaign(args.campaign)
    if not camp:
        print("未找到可用战役，请检查 campaigns.json。")
        sys.exit(1)
    hunt_leads(
        camp,
        min_intent=args.min_intent,
        ignore_seen=args.ignore_seen,
        max_workers=args.workers,
    )


def main():
    parser = argparse.ArgumentParser(
        prog="lead-hunter",
        description="独立开发者引流获客引擎：获客素材工厂 + 精准求助线索雷达",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pool = sub.add_parser("pool", help="查看 demand-radar 沉淀的高分需求库")
    p_pool.set_defaults(func=cmd_pool)

    p_camp = sub.add_parser("campaigns", help="查看当前已配置的获客战役")
    p_camp.set_defaults(func=cmd_campaigns)

    p_init = sub.add_parser("init-campaign", help="将需求库中的某条高分需求一键转为获客战役")
    p_init.add_argument("--pool", type=int, required=True, help="需求库序号（通过 pool 命令查看）")
    p_init.set_defaults(func=cmd_init_campaign)

    p_gen = sub.add_parser("gen", help="生成小红书爆款脚本 + 论坛去广告引流话术 + 私域转化包")
    p_gen.add_argument("--campaign", type=str, default=None, help="指定战役 ID（默认用 active_campaign）")
    p_gen.add_argument("--pool", type=int, default=None, help="直接基于 demand-radar 需求库序号生成")
    p_gen.set_defaults(func=cmd_gen)

    p_hunt = sub.add_parser("hunt", help="精准蹲守正在发帖求助的目标客户，自动生成定制回帖草稿")
    p_hunt.add_argument("--campaign", type=str, default=None, help="指定战役 ID（默认用 active_campaign）")
    p_hunt.add_argument("--min-intent", type=int, default=6, help="最低购买/试用转化意向分（默认 6）")
    p_hunt.add_argument("--ignore-seen", action="store_true", help="忽略历史去重，重新扫描")
    p_hunt.add_argument("--workers", type=int, default=4, help="并发评估线程数（默认 4）")
    p_hunt.set_defaults(func=cmd_hunt)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
