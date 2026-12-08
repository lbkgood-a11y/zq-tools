export default defineContentScript({
  matches: ['https://www.xiaohongshu.com/*'],
  main() {
    browser.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      if (msg?.type !== 'SCRAPE_XHS') return;

      const title =
        document.querySelector('#detail-title, .title')?.textContent?.trim() || '未获取到标题';
      const desc =
        document.querySelector('#detail-desc, .desc')?.textContent?.trim() || '';

      // 兼容小红书常见评论节点，过滤“蹲”“求链接”等无效短评
      const nodes = document.querySelectorAll('.comment-item .content, .note-text');
      const seen = new Set<string>();
      const comments: string[] = [];

      nodes.forEach((el) => {
        const text = el.textContent?.trim().replace(/\s+/g, ' ') || '';
        if (text.length >= 6 && !seen.has(text)) {
          seen.add(text);
          comments.push(text);
        }
      });

      sendResponse({
        title,
        desc: desc.slice(0, 300),
        comments: comments.slice(0, 150), // 控制上下文长度与 Token 成本
      });
      return true;
    });
  },
});
