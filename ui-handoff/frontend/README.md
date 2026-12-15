# SCUT News 磨砂玻璃 UI 预览

双击 `index.html` 即可打开。桌面首页、手机首页、搜索结果、文章摘要和统计均共用一个玻璃外壳。可试搜 `robotics`、`research` 或 `no-match`。

- `index.html` 放公共外壳与页面区域。
- `style.css` 放配色、组件和手机布局。
- `stories.js` 放十条示例新闻、短摘要和原文链接。头条和中栏使用 `assets/news/` 里的原报道配图，右栏维持纯文字列表并按样本日期排序。
- `app.js` 只提供预览交互。团队集成时，把公共外壳迁入 `src/web/templates/base.html`，让首页、结果页及详情页继承它；样式和图片放入已有 `src/web/static/`，检索继续使用仓库现有 Flask 路由和数据。

校园背景 `assets/campus.jpg` 为对话中选定的用户提供照片。接入时，请从爬虫输出中按新闻记录读取可用的原报道图，缺图或加载失败时按纯文字显示。头条和中栏的示例图片已随前端提供，原报道链接见 `stories.js`。视觉布局参考 [Vision Pro News Portal Design](https://dribbble.com/shots/24728276-Vision-Pro-News-Portal-Design)。
