# 知盘数据定时更新（GitHub Actions）

解决云电脑休眠导致数据停更的问题。GitHub Actions 在云端定时运行，不依赖本地电脑在线。

## 模块
| 模块 | 数据文件 | 定时（UTC） | 北京时间 |
|---|---|---|---|
| 红杉七策略 | data/sequoia.json | 工作日 07:40 | 15:40 |
| 连板天梯 | data/zt_ladder.json | 工作日 1-7 点每30分 | 9:30-15:00 |

## 数据源
- 红杉：腾讯 HTTP 前复权日K（主板非ST 3053 只静态清单），策略条件照搬 sngyai/Sequoia
- 连板：同花顺涨停池（境外可达实测）
- 定增：akshare 东财，境外不可达时降级为空并注明，不造假

## 前端读取
jsDelivr：`https://cdn.jsdelivr.net/gh/jldjxgxt/zhpan-data@main/data/sequoia.json`

## 手动触发
Actions 页 → 「知盘数据定时更新」→ Run workflow
