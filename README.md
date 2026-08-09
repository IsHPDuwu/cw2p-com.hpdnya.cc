# 集控

Class Widgets 2 集控终端插件，插件 ID 为 `com.hpdnya.cc`。

插件通过每 10 秒一次的 HTTP 同步连接 FastAPI 管理服务，接收课表、类型化策略、通知和受控运维命令。设备令牌保存在系统凭据存储中，不写入 Class Widgets 配置文件。
