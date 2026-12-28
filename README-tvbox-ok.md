# 修复版点播接口（2026-12-28）

- CF 地址（点播框填）：https://all.mimmin2027.ccwu.cc/ok.json
- GitHub raw：https://raw.githubusercontent.com/minmin2024533/jilu/main/ok.json
- 全量版：ok-full.json（50 站）；修复版 ok.json（47 站，剔除 3 个分类/搜索均为空的站）
- 多仓：store.json（修复版/全量版/直播聚合，点房子切换）
- py/ 为清理联系方式（TG 群链接、作者署名）后的爬虫脚本，CF 的 /ok/py/NN.py 从本仓库 raw 读取后转发。
- 弹幕站 jar/ext 加速域名已换可用镜像，失效的相对路径 ext 与超时弹幕源已去掉。
