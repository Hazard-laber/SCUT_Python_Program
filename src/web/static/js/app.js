/* ============================================================
   前端小增强（不依赖任何库）
   1. 按 "/" 聚焦搜索框，Esc 清空并失焦
   2. 搜索框为空时提交，直接回首页
   3. 带 data-autosubmit 的选择框（排序）变化即提交
   4. 日期筛选改动后自动提交
   核心检索逻辑全部在后端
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

  // 3 —— 排序下拉框变化即提交
  document.querySelectorAll('[data-autosubmit]').forEach(function (control) {
    control.addEventListener('change', function () {
      if (control.form && control.form.reportValidity()) {
        control.form.submit();
      }
    });
  });

  // 4 —— 日期区间改动即提交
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
