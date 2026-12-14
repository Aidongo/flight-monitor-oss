# JiPiao 报价依赖配置

真实询价涉及第三方服务。仅在已获得相应许可的情况下启用，遵守[携程用户协议](https://rulecenter.ctrip.com/statics/rule/72/latest.html)及[同程旅行服务协议](https://www.ly.com/public/Lawprotocols)。携程限制未经许可的第三方工具登录与自动化操作。代码的 MIT 许可不授予平台访问权或数据使用权。

先按 [README](../README.md) 构建前端。以下命令假设使用 ./runtime，切换前请先停止正在运行的管理页。

监控主程序使用 Python 3.10+ 标准库。报价子进程使用 JiPiao 目录内 `.venv/bin/python` 与 Playwright。监控不会启动 JiPiao 自带调度器、存储或推送。

## 使用已有登录目录

已有部署优先继续使用原 JiPiao 项目，不复制浏览器 profile：

```sh
export JIPIAO_ROOT="/absolute/path/to/JiPiao"
python3 app.py serve --data-dir ./runtime
```

该目录必须包含当前明细接口 `core/flight_details.py`、`core/page_cards.py`、`core/international_flights.py`，以及当前携程／同程爬虫。未适配的上游版本不能提供本程序所需粒度。

解析顺序为：适配器配置中的 `root`、`JIPIAO_ROOT`、私有运行目录中的 `jipiao-source.json`、仓库内 `vendor/JiPiao`。安装 launchd 时保存所选根目录；已有安装保留原路径与登录态。

## 新环境使用仓库内源码

从本项目根目录执行：

```sh
python3 -m venv vendor/JiPiao/.venv
vendor/JiPiao/.venv/bin/python -m pip install -r vendor/JiPiao/requirements.txt
vendor/JiPiao/.venv/bin/python -m playwright install chromium
```

配置登录入口，平台登录由用户在可见浏览器完成：

```sh
cd vendor/JiPiao
cp config.example.yaml config.yaml
.venv/bin/python main.py --login ctrip
.venv/bin/python main.py --login tongcheng
cd ../..
python3 app.py serve --data-dir ./runtime
```

登录时仅使用 JiPiao 的原始 `user_data` 根目录，爬虫会追加各平台子目录。运行入口先后核对会员中心；目录存在不代表已登录。登录失败、未知、空结果及超时明确返回，不能匿名替代或写成 0 元。

若在已有运行环境登录，应先等待询价结束并暂停后台，或让其他客户端使用同一平台锁文件，避免并发访问 profile。不要删除 Chromium 锁或复制登录目录强行使用。配置、登录目录和虚拟环境均被 Git 忽略。

## 已验证能力

携程主用、同程备用，串行询价。当前监控仅验证 1 位成人、经济舱、CNY，直飞或已校验的一次中转候选。主用已有有效报价的单元不会因为备用更便宜而切换。

国际仅携程 FOC↔SIN、XMN↔SIN；同程国际未通过页面展示价核验，未启用。其他国际航线、舱位及多成人不能冒充支持。国内含税状态未知时按未知保存。

默认 `safe_fetch` 的航线日期最低价只作为诊断。本程序调用 `safe_fetch_details`，核对当次完整航段、政策价和页面卡片；已保存 JSON 不参与实时报价。

以上是已经验证的接入范围，不保证第三方站点、接口或登录状态持续不变。
