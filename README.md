# SecPaper

七个网络安全会议近十年主会论文的静态索引，采用 [StyleKit editorial](https://www.stylekit.top/api/design/editorial/design.md?locale=zh) 风格。论文元数据来自 [DBLP](https://dblp.org/)；每条记录优先链接到会议官方详情页，否则使用出版商、DOI 或 DBLP 页面。摘要优先按 DOI 从 [OpenAlex](https://openalex.org/) 匹配；USENIX Security 从会议官网按详情页链接匹配，NDSS 按 OpenAlex 会议来源、标题和年份匹配并用官网详情页补缺。无法确认时显示“暂无摘要”。

## 本地运行

需要 Python 3.12+，无需第三方依赖。

```sh
python -m unittest discover -s tests -v
python scripts/update_catalog.py
python -m http.server 8000 -d site
```

打开 `http://localhost:8000`。仓库中的 `site/data.json` 是初始数据快照；本地更新会覆盖该文件。

## GitHub Pages

将项目推送到 GitHub 仓库的 `main` 分支，在仓库设置的 **Pages → Build and deployment** 中选择 **GitHub Actions**。工作流会在推送、手动触发及每天 00:17 UTC（北京时间 08:17）时重新生成数据并部署。若抓取或测试失败，部署步骤不会运行，已发布版本保持不变。GitHub 定时工作流可能延迟，公开仓库连续 60 天无活动时也可能停用。

只收录 DBLP 中标为相应主会的正式论文；Workshop、前言等条目会被排除。上游 DBLP 的收录时间会影响新论文出现在索引中的时间。
