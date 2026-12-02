// QQ 机器人端点唯一真源（2026-11-29）
//
// 生产环境已迁到手机（小米6 / postmarketOS 纯 Linux 直跑），旧地址
// 127.0.0.1:8080（Windows 容器）全部作废。页面/接口需要机器人地址时**只能**
// 从这里取，禁止再散落硬编码——上一轮就是因为两处硬编码 8080，
// 换部署形态后「配置/对话」整块静默失效却没人发现。
//
// 改了手机 IP（或换机）只改这一处。
export const QQ_PHONE_HOST = '192.168.0.50'

// 官方机器人（qq-bridge）：反向 WS + /api/qq/* 业务接口
export const BRIDGE_BASE = `http://${QQ_PHONE_HOST}:8081`

// 个人机器人（qq_bridge_snowluma，独立进程独立库）：表情包/自我设定等
// 只属于个人机器人的接口都在这个端口，别拿去调官方机器人（两套 .env、两套 data/）。
export const PERSONAL_BASE = `http://${QQ_PHONE_HOST}:8082`

// 微信/QQ 登录页（noVNC）
export const VNC_URL = `http://${QQ_PHONE_HOST}:6081/vnc.html`

// 自研日志面板
export const LOGVIEW_URL = `http://${QQ_PHONE_HOST}:8091/`
