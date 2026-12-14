# 报价与存储边界

调度器依赖 QuoteService 与 MonitorStore，不依赖具体爬虫或数据库。真实渠道仍为 JiPiao 携程主用、同程备用，实际询价继续串行，原 profile 与跨进程锁保持。

调用链：Engine → QuoteService → ChannelRouter → QuoteAdapter.fetch。

存储链：Engine → MonitorStore → ObservationService → PriceRepository.commit_observation → SQLitePriceRepository。

contracts.py 定义 QuoteAdapter、QuoteRequest、FlightQuote、QuoteBatch。repository_ports.py 定义存储接口。旧 Store / JiPiaoProvider 的调用方式保留兼容入口。

## 新增报价来源

1. 编写一个适配器，实现 adapter_id、label、capabilities、check_runtime、health、fetch。
2. 在 provider_registry 中 register_adapter 注册工厂。
3. 私有 runtime/provider-config.json 选择已注册适配器，重启原后台。未注册或无效配置明确失败，不退回默认来源。

配置示意（不是已接入的新服务）：

    {"adapter":"vendor_api","primary":"vendor_channel","backup":null,"options":{},"comparison_namespace":"vendor_api:v1"}

目前只有真实 JiPiao 适配器注册到正式环境。fixture_api 只存在于离线单元测试，不是可调用的第三方价格服务。

## 报价契约

fetch 接收 provider、origin、destination、date、adults、cabin、currency，返回 schema_version=1、原 request、status、provider_status、queried_at、flights、errors 等字段。

批次 data_grain 为 itinerary_candidates；每个有效报价 data_grain 为 itinerary，并提供价格分、币种、人数、舱位、价格口径、税费状态、抓取时间、机场、起降日期与时区、完整航段、换乘和经停类型。航段时间必须带偏移，并与报价首末时间一致。

saved_login 适配器必须验证原登录态，并在批次与报价标记 verified；api 适配器必须基于真实凭证校验标记 auth_status=verified。认证无法确认不能采用报价。当前没有公开匿名认证模式的自动回退。

通用校验检查请求一致性、正整数金额、粒度、认证、抓取时间、机场日期、人数舱位币种、时区与完整航段。来源专属的政策／页面金额核对仍由适配器负责。不能用通用字段齐全替代实际来源验证。

航线日期最低价只放 route_date_minimum_candidates，不能填入 flights 或指定时段。失败和未覆盖不表示无票，不生成 0 元价格。

capabilities 描述已验证范围：人数、舱位、中转类型、币种、粒度、机场时区、渠道支持航线、查询链接域名及路径、显示名称、诊断文案。页面从这些信息展示能力及健康状态，不需要为每个新渠道增加专属判断。

## 比较与历史

同一主备配置只在主用没有对应单元有效报价时使用备用，下一轮重新尝试主用。主用已有报价不被更便宜的备用覆盖。取消后不继续询价。

仅行程名称、方向名称或时段名称变化，保持版本、状态、查询节奏和历史最低价。真正改变日期、城市、时间边界、人数、舱位或中转条件时才建立新版本。仅保存会暂停；保存并启动在同一事务写入配置和启动状态。

价格／税费／人数口径发生变化时，不与原最低价比较。切换采集来源默认独立比较；同一适配器口径升级需要新的 comparison_namespace，保留旧配置和通知。

ObservationService 的比较决定在存储事务内部执行。观测与 best 更新保持原子性；轮次结束的持久化通知事件、恢复和去重机制保持。首次有效报价静默建立基线，失败、缺价和上涨不清除历史。

SQLite 是当前真实存储实现。替换存储需实现 MonitorRepository 的行程、轮次、观测、查询与 outbox 接口，再通过 repository_factory 注册选择；不需要修改报价适配器。storage-config.json 默认 backend=sqlite。

## 验证边界

test_optimization.py 的第三种适配器为明确标记的离线模拟：验证新适配器可沿用 Engine、存储与通知业务，并验证认证／粒度／新鲜度拒绝、价格口径隔离、标签修改、覆盖计数、分页、历史通知与保存并启动。真实 JiPiao 请求另行记录，历史快照不作实时报价。
