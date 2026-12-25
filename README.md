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
- 自动导出播放列表快照到 HA 配置目录 `eversolo_playlist/`：队列、
  当前曲目或播放状态变化时自动更新，供其他程序读取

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

## 播放列表自动导出

集成轮询 `getState` 时，一旦发现以下任一变化，就会在后台重新获取完整队列并刷新
`<HA配置目录>/eversolo_playlist/`，不需要手动操作或使用外部脚本：

- `playQueueChangedTime` / `updateQueue` 变化（播放队列增删、重排）
- 当前曲目 `playingMusic.id` 变化
- 播放状态变化（播放 / 暂停 / 待机）

导出文件（字段参照 Home Assistant 实体状态属性）：

- `playlist.json`：完整 JSON（设备、队列、播放状态、曲目属性、原始数据）
- `playlist.jsonl`：每行一首曲目 JSON
- `playlist.txt` / `tracks/*.txt`：`key: value` 属性文本
- `current_state.txt`：当前播放状态与曲目属性
- `raw_getState.json` / `raw_getPlayQueue.json`：原始 API 返回

曲目属性包含 `media_content_id`、`media_content_type`、`media_duration`、
`media_position`、`media_title`、`media_artist`、`media_album_name`、
`entity_picture`、`active`、`music_id`、`music_type`、`source`、`app_id`、
`active_queue`、`playlist_id`、`playlist_uri` 等。

`playlist.json` 顶层和 `current_state.txt` 还会包含播放列表标识：

- `playlist_id` / `active_queue`：由有线网卡 MAC + 队列 id 组成的稳定标识，
  例如 `eversolo-800a805cffb3-queue-0`
- `playlist_uri`：`eversolo://queue`
- `playlist_name` / `source`：`Eversolo Queue`
- `app_id`：`eversolo_player`
- `integration_id`：集成标识，值为 `AIKS`
- `queue.id`、`queue.total_duration_ms`、`queue.can_add_playlist` 等原始队列信息

### 实体属性中显示播放列表地址

媒体播放器实体 `media_player.dmp_a6_media_player` 的额外状态属性（HA 开发者工具
“当前实体状态” → “属性”/“筛选属性”中可见）会显示：

- `playlist_dir`：播放列表目录，例如 `/config/eversolo_playlist`
- `playlist_path`：完整 JSON 文件地址，例如 `/config/eversolo_playlist/playlist.json`
- `playlist_updated_at`：最近一次导出时间（UTC）
- `playlist_total`：播放列表曲目总数
- `playlist_active_index`：当前曲目在队列中的索引（0-based，无匹配时为空）
- `playlist_id` / `active_queue`：播放列表标识，如 `eversolo-800a805cffb3-queue-0`
- `playlist_uri`：播放列表 URI `eversolo://queue`
- `playlist_name`：`Eversolo Queue`
- `source`：`Eversolo Queue`
- `app_id`：`eversolo_player`
- `integration_id`：集成标识，值为 `AIKS`

其他集成可以这样读取地址：

```python
entity = hass.states.get("media_player.dmp_a6_media_player")
playlist_json = entity.attributes["playlist_path"]
playlist_dir = entity.attributes["playlist_dir"]
```

## 反馈

[提交 Issue](https://github.com/liujun1223/eversolo_player/issues)
