# Eversolo Player for Home Assistant

通过局域网 HTTP API 控制艾索洛（Eversolo）播放器的 Home Assistant 自定义集成，默认端口 `9529`。

## 功能

- 播放/暂停/停止、上一首/下一首
- 音量加减、静音、开机
- 浏览当前播放队列：每页 10 首，超过 10 首自动提供上一页/下一页
- 点击播放队列中的曲目直接点播并立即显示当前曲目
- 状态轮询：正常 1 秒一次；操作后 5 秒内每 0.25 秒快速刷新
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

## 说明

- 播放器与 Home Assistant 需在同一局域网，且播放器已开启网络控制。
- 控制接口基于 Eversolo API 文档（`/MusicControl/v2/*`）；点播使用
  `playMusic?type=0&musicId=...&musicType=...&trackIndex=...`。
- 已在 DMP-A6（固件 v1.6.40）上验证：播放队列点播、播放/暂停、
  每页 10 首分页、状态码 `3=播放` / `4=暂停`。

## 反馈

[提交 Issue](https://github.com/liujun1223/eversolo_player/issues)
