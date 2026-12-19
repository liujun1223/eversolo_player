# Eversolo Player for Home Assistant

通过局域网 HTTP API 控制艾索洛（Eversolo）播放器的 Home Assistant 自定义集成，默认端口 `9529`。

## 功能

- 播放/暂停/停止、上一首/下一首
- 音量加减、静音
- 关机（`setPowerOption tag=poweroff`）；开机支持有线 Wake-on-LAN
- 浏览当前播放队列：每页 10 首，超过 10 首自动提供上一页/下一页
- 点击播放队列中的曲目直接点播并立即显示当前曲目
- 状态轮询：正常 0.2 秒一次；操作后 3 秒内每 0.08 秒快速刷新
- 封面、曲名、歌手、专辑、进度、时长、音量等状态

## 安装

### 通过 HACS 安装（推荐）

1. 打开 HACS → Integrations，搜索 "Eversolo Player"
2. 点击下载并重启 HA

### 通过自定义仓库安装

如果 HACS 搜索不到（例如使用的 HACS 版本较旧或缓存未更新）：

1. HACS → Integrations → 右上角 ⋮ → Custom repositories
2. 填入 `https://github.com/liujun1223/eversolo_player`，类别选 Integration
3. 搜索并安装 "Eversolo Player"，重启 HA

### 手动安装

1. 下载 `custom_components/eversolo_player` 文件夹
2. 复制到 HA 的 `custom_components` 目录
3. 重启 HA

## 配置

1. 设置 → 设备与服务 → 添加集成
2. 搜索 "Eversolo Player"
3. 填写播放器的 IP 地址和 HTTP 控制端口（默认 `9529`）
4. 可选：填写有线网卡 MAC 地址（如 `80:0A:80:5C:FF:B3` 或 `800a805cffb3`），用于关机后的网络唤醒。设备在线时集成也会自动从 `getState.deviceInfo.net_mac` 保存 MAC。

## 说明

- 播放器与 Home Assistant 需在同一局域网，且播放器已开启网络控制。
- 控制接口基于 Eversolo API 文档（`/MusicControl/v2/*`）；点播使用
  `playMusic?type=0&musicId=...&musicType=...&trackIndex=...`。
- 关机使用 `setPowerOption?tag=poweroff`。开机使用 Wake-on-LAN：向有线网卡 MAC
  广播魔术包（UDP 9517，`255.255.255.255` 及同网段 `/24` 定向广播），并附带一次
  短超时的 `Key.PowerOn` 尝试。
- ⚠️ 网络开机需要设备硬件/固件支持 WOL 并使用有线网络。实测 DMP-A6（Gen1，
  固件 v1.6.40，`ableRemoteBoot=false`）关机成功，但发送 WOL 后无法自动唤醒，
  需要手动按电源键；Gen2 等支持 WOL 的机型可使用开机按钮。
- 已在 DMP-A6（固件 v1.6.40）上验证：播放队列点播、播放/暂停、
  每页 10 首分页、关机、状态码 `3=播放` / `4=暂停` / `0=开机就绪`。

## 反馈

[提交 Issue](https://github.com/liujun1223/eversolo_player/issues)
