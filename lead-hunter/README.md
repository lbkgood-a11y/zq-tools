# Lead Hunter — 独立开发者引流获客引擎

与同级目录的 `demand-radar` 无缝衔接，专门解决独立开发者“**有需求、能开发，但缺获客和前 20 个种子客户**”的最后一公里问题。

## 核心工作流（Distribution-First）

1. **选定 1 个微工具战役**：从 `demand-radar/demands_pool.jsonl` 挑一条高分需求，一键转化为获客战役（或直接使用内置战役）。
2. **先出获客素材测水花（`gen`）**：一键生成 **3 套小红书 15 秒前后对比录屏脚本 + 封面大字方案 + 3 套论坛去广告自然引流模板 + 私域转付费话术**，先发出去验证真实陌生人反馈。
3. **每日蹲守正在流血的精准客户（`hunt`）**：自动扫描知无不言、福步外贸、小众软件中**正在为该具体问题发帖求助的人**，评估转化意向并生成**一对一定制真诚回帖草稿**，每天花 5 分钟精准截流。

## 快速开始

项目会自动复用 `../demand-radar/.env` 中的 `LLM_API_KEY`（也可在本目录新建 `.env` 单独配置）。

```powershell
cd lead-hunter

# 1. 查看 demand-radar 沉淀的高分需求库
python cli.py pool

# 2. 查看当前配置的获客战役（内置：外贸单证核对 / 多Excel发票查重）
python cli.py campaigns

# 3. 为当前激活战役生成全套「小红书 + 论坛 + 私域」获客素材包
python cli.py gen

# 也可以直接指定需求库序号生成（例如第 1 条）
python cli.py gen --pool 1

# 4. 精准蹲守正在发帖求助的目标客户，并生成定制回帖草稿
python cli.py hunt

# 5. 把需求库里的新需求一键变成正式获客战役
python cli.py init-campaign --pool 3
```

所有生成的素材包与每日精准客户截流清单均保存在 `lead-hunter/output/` 目录。
