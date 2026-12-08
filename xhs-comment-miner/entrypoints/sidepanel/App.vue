<script setup lang="ts">
import { ref } from 'vue';

interface PainPoint {
  point: string;
  quote: string;
}

interface ViralTopic {
  title: string;
  angle: string;
}

interface AnalysisReport {
  pain_points: PainPoint[];
  hidden_needs: string[];
  viral_topics: ViralTopic[];
  emotion_words?: string[];
}

const apiKey = ref(localStorage.getItem('llm_api_key') || '');
const baseUrl = ref(localStorage.getItem('llm_base_url') || 'https://api.deepseek.com/v1');
const model = ref(localStorage.getItem('llm_model') || 'deepseek-chat');

const showConfig = ref(false);
const loading = ref(false);
const status = ref('');
const copied = ref(false);
const report = ref<AnalysisReport | null>(null);

const SYSTEM_PROMPT = `你是顶级小红书内容与电商选品分析师。请根据给定的笔记标题和评论区真实发言，输出严格的 JSON（不要包含 markdown 代码块标记），结构如下：
{
  "pain_points": [{"point": "痛点概括", "quote": "评论原话引用"}],
  "hidden_needs": ["未被满足的隐性需求1", "隐性需求2"],
  "viral_topics": [{"title": "可直接抄的截流爆款标题", "angle": "切入角度与内容结构"}],
  "emotion_words": ["高频情绪词1", "情绪词2"]
}
要求：pain_points 严格只输出 5 条，按高频度降序排列；hidden_needs 与 viral_topics 各输出 3 到 5 条高价值内容。`;

async function analyze() {
  if (!apiKey.value.trim()) {
    showConfig.value = true;
    status.value = '请先填入 API Key';
    return;
  }
  localStorage.setItem('llm_api_key', apiKey.value.trim());
  localStorage.setItem('llm_base_url', baseUrl.value.trim());
  localStorage.setItem('llm_model', model.value.trim());

  showConfig.value = false;
  loading.value = true;
  copied.value = false;
  report.value = null;
  status.value = '正在抓取当前页面评论...';

  try {
    const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) throw new Error('未找到当前标签页');

    const scraped = await browser.tabs.sendMessage(tab.id, { type: 'SCRAPE_XHS' });
    if (!scraped?.comments?.length) {
      throw new Error('未抓到评论，请先打开一篇笔记并向下滚动加载评论区');
    }

    status.value = `已抓取 ${scraped.comments.length} 条有效评论，正在提炼痛点与选题...`;

    const endpoint = `${baseUrl.value.trim().replace(/\/+$/, '')}/chat/completions`;
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${apiKey.value.trim()}`,
      },
      body: JSON.stringify({
        model: model.value.trim(),
        temperature: 0.3,
        response_format: { type: 'json_object' },
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          {
            role: 'user',
            content: `笔记标题：${scraped.title}\n正文摘要：${scraped.desc}\n评论列表：\n${scraped.comments.join('\n')}`,
          },
        ],
      }),
    });

    const data = await res.json();
    if (!res.ok) {
      throw new Error(data?.error?.message || `请求失败 (${res.status})`);
    }

    const rawContent: string = data.choices?.[0]?.message?.content || '';
    const cleaned = rawContent
      .trim()
      .replace(/^```(?:json)?\s*/i, '')
      .replace(/\s*```$/, '');
    const parsed = JSON.parse(cleaned) as AnalysisReport;
    report.value = {
      ...parsed,
      pain_points: (parsed.pain_points || []).slice(0, 5),
    };
    status.value = `分析完成 · 基于 ${scraped.comments.length} 条真实评论`;
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    status.value = `出错：${message}`;
  } finally {
    loading.value = false;
  }
}

async function copyMarkdown() {
  if (!report.value) return;
  const r = report.value;
  const md = [
    `## 高频痛点 Top 5`,
    ...(r.pain_points || []).map((p, i) => `${i + 1}. **${p.point}**\n   > “${p.quote}”`),
    `\n## 未满足的隐性需求`,
    ...(r.hidden_needs || []).map((n) => `- ${n}`),
    `\n## 截流爆款选题`,
    ...(r.viral_topics || []).map((t) => `- **${t.title}**\n  角度：${t.angle}`),
  ].join('\n');
  await navigator.clipboard.writeText(md);
  copied.value = true;
  status.value = '已复制 Markdown 报告到剪贴板';
}
</script>

<template>
  <div class="miner-app">
    <header class="header">
      <div class="brand">
        <span class="brand-dot" />
        <h3 class="title">小红书评论区挖金</h3>
      </div>
      <button
        type="button"
        class="config-toggle"
        :class="{ active: showConfig }"
        @click="showConfig = !showConfig"
        title="模型配置"
      >
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
        <span>配置</span>
      </button>
    </header>

    <div v-if="showConfig" class="config-panel">
      <label class="field">
        <span>Base URL</span>
        <input v-model="baseUrl" placeholder="https://api.deepseek.com/v1" />
      </label>
      <label class="field">
        <span>Model 名称</span>
        <input v-model="model" placeholder="deepseek-chat" />
      </label>
      <label class="field">
        <span>API Key</span>
        <input v-model="apiKey" type="password" placeholder="sk-..." />
      </label>
    </div>

    <button class="primary-btn" @click="analyze" :disabled="loading">
      {{ loading ? '正在深度挖掘评论区...' : '一键挖掘当前评论区' }}
    </button>

    <p v-if="status" class="status">{{ status }}</p>

    <div v-if="report" class="report">
      <div class="report-toolbar">
        <span class="report-badge">洞察报告</span>
        <button type="button" class="copy-btn" @click="copyMarkdown">
          {{ copied ? '✓ 已复制' : '复制 Markdown' }}
        </button>
      </div>

      <section class="section">
        <h4 class="section-title">🔥 高频痛点 Top 5</h4>
        <div v-for="(item, i) in report.pain_points" :key="i" class="card">
          <div class="card-head">
            <span class="rank">{{ i + 1 }}</span>
            <strong class="card-title">{{ item.point }}</strong>
          </div>
          <div class="quote">“{{ item.quote }}”</div>
        </div>
      </section>

      <section class="section">
        <h4 class="section-title">💡 未满足的隐性需求</h4>
        <div v-for="(item, i) in report.hidden_needs" :key="i" class="card card-text">
          {{ item }}
        </div>
      </section>

      <section class="section">
        <h4 class="section-title">🚀 可直接抄的截流选题</h4>
        <div v-for="(item, i) in report.viral_topics" :key="i" class="card">
          <strong class="card-title">{{ item.title }}</strong>
          <div class="angle">{{ item.angle }}</div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.miner-app {
  padding: 16px;
  font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Segoe UI', sans-serif;
  font-size: 13px;
  color: #1f2329;
  line-height: 1.5;
}

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
}

.brand-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #ff2442;
  flex-shrink: 0;
}

.title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: #111827;
}

.config-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #8c939d;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.config-toggle:hover,
.config-toggle.active {
  background: #f7f8fa;
  border-color: #e5e7eb;
  color: #374151;
}

.config-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: #f7f8fa;
  border: 1px solid #eceef2;
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: #6b7280;
}

.field input {
  padding: 7px 10px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  font-size: 12px;
  background: #fff;
  color: #1f2329;
  outline: none;
}

.field input:focus {
  border-color: #ff2442;
}

.primary-btn {
  width: 100%;
  padding: 11px 14px;
  background: #ff2442;
  color: #fff;
  border: none;
  border-radius: 8px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
  box-shadow: 0 2px 8px rgba(255, 36, 66, 0.22);
  transition: opacity 0.15s ease, transform 0.1s ease;
}

.primary-btn:hover:not(:disabled) {
  opacity: 0.92;
}

.primary-btn:active:not(:disabled) {
  transform: scale(0.99);
}

.primary-btn:disabled {
  opacity: 0.65;
  cursor: not-allowed;
}

.status {
  margin: 10px 0 0;
  color: #6b7280;
  font-size: 12px;
}

.report {
  margin-top: 16px;
}

.report-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid #f0f1f4;
}

.report-badge {
  font-size: 12px;
  font-weight: 600;
  color: #ff2442;
  background: rgba(255, 36, 66, 0.08);
  padding: 2px 8px;
  border-radius: 999px;
}

.copy-btn {
  padding: 4px 10px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fff;
  color: #374151;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.copy-btn:hover {
  background: #f7f8fa;
  border-color: #d1d5db;
}

.section {
  margin-bottom: 16px;
}

.section-title {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: 700;
  color: #111827;
}

.card {
  background: #f7f8fa;
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 8px;
}

.card-head {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}

.rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  margin-top: 1px;
  border-radius: 5px;
  background: rgba(255, 36, 66, 0.1);
  color: #ff2442;
  font-size: 11px;
  font-weight: 700;
}

.card-title {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: #1f2329;
  line-height: 1.45;
}

.quote {
  margin-top: 6px;
  padding-left: 8px;
  border-left: 3px solid #d1d5db;
  color: #6b7280;
  font-size: 12px;
  line-height: 1.5;
}

.card-text {
  color: #374151;
  font-size: 13px;
}

.angle {
  margin-top: 5px;
  color: #59606b;
  font-size: 12px;
  line-height: 1.5;
}
</style>
