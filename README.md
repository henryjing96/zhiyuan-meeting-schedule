# 智源大会日程选择时间线

静态单页日程工具，用于按时间线查看 2026 北京智源大会的并行活动，并在浏览器本地收藏个人路线。

## 本地生成

```bash
python3 scripts/build_schedule_page.py
```

## 本地预览

```bash
python3 -m http.server 30081
```

然后打开：

```text
http://127.0.0.1:30081/
```

## 部署到 Vercel

- Framework Preset: `Other`
- Build Command: 留空
- Output Directory: `.`
- Install Command: 留空

`index.html` 是已生成的静态页面；`scripts/build_schedule_page.py` 用于在官方日程变化时重新生成页面。
