/* ============================================================
   前端小增强（不依赖任何库）
   1. 按 "/" 聚焦搜索框，Esc 清空并失焦
   2. 搜索框为空时提交，直接回首页，而不是跳到一个空结果页
   3. 日期筛选改动后自动提交（少点一次"筛选"）
   核心检索逻辑全部在后端，这里只做交互糖
   ============================================================ */

(function () {
  'use strict';

  const searchInput = document.querySelector('input[type="search"][name="q"]');

  // 1 & 2 —— 键盘快捷键 + 空查询处理
  if (searchInput) {
    document.addEventListener('keydown', function (event) {
      const tag = (event.target.tagName || '').toLowerCase();
      const typing = tag === 'input' || tag === 'textarea' || event.target.isContentEditable;

      if (event.key === '/' && !typing) {
        event.preventDefault();
        searchInput.focus();
        searchInput.select();
      }

      if (event.key === 'Escape' && document.activeElement === searchInput) {
        searchInput.value = '';
        searchInput.blur();
      }
    });

    const form = searchInput.form;
    if (form) {
      form.addEventListener('submit', function (event) {
        if (!searchInput.value.trim()) {
          event.preventDefault();
          window.location.href = '/';
        }
      });
    }
  }

  // 3 —— 日期区间改动即提交
  const dateFilter = document.querySelector('.date-filter');
  if (dateFilter) {
    dateFilter.querySelectorAll('input[type="date"]').forEach(function (input) {
      input.addEventListener('change', function () {
        if (dateFilter.reportValidity()) {
          dateFilter.submit();
        }
      });
    });
  }
})();
