"""Constants for the Eversolo Player integration."""

DOMAIN = "eversolo_player"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_MAC = "mac"

# 默认 HTTP API 端口
DEFAULT_PORT = 9529

# Wake-on-LAN (官方文档: 广播 255.255.255.255, UDP 9517, 有线网卡 MAC)
WOL_PORT = 9517
WOL_BROADCAST = "255.255.255.255"

# HTTP API 基础路径
BASE_PATH_V2 = "/MusicControl/v2"
BASE_PATH_V1 = "/MusicControl"
BASE_PATH_CONTROL_CENTER = "/ControlCenter/RemoteControl/sendkey"

# 播放状态 state 值 (从 getState 返回)
# 实测 DMP-A6 fw=v1.6.40 与官方文档示例: 3 = 播放 (position 递增), 4 = 暂停
# 0 = 加载/切歌中, 1 = 停止
STATE_PLAYING = 3
STATE_PAUSED = 4
STATE_STOPPED = 1
STATE_LOADING = 0

# 播放队列每页条数 (Home Assistant 媒体浏览器分页)
PLAYLIST_PAGE_SIZE = 10

# 自动导出的播放列表快照目录 (位于 Home Assistant 配置目录下)
PLAYLIST_EXPORT_DIR = "eversolo_playlist"

# ----- MusicControl API -----

# 状态查询
API_GET_STATE = f"{BASE_PATH_V2}/getState"
API_GET_VOLUME = f"{BASE_PATH_V2}/getVolume"

# 播放控制 (实测有效, DMP-A6 fw=v1.6.40)
API_PLAY_OR_PAUSE = f"{BASE_PATH_V2}/playOrPause"  # 播放/暂停切换 (toggle)
API_PLAY_NEXT = f"{BASE_PATH_V2}/playNext"         # 切下一首 (GET 无参数)
API_PLAY_LAST = f"{BASE_PATH_V2}/playLast"         # 切上一首 (GET 无参数)
API_SEEK_TO = f"{BASE_PATH_V2}/seekTo"              # 跳转 (参数不校验)

# 播放列表 / 搜索 (实测有效)
API_GET_PLAY_QUEUE = f"{BASE_PATH_V2}/getPlayQueue"  # 返回当前播放队列 array
API_PLAY_MUSIC = f"{BASE_PATH_V2}/playMusic"         # 从播放队列点播 (type=0)
API_SEARCH_MUSIC = f"{BASE_PATH_V2}/searchMusicV2"    # 搜索音乐
API_SEARCH_ARTIST = f"{BASE_PATH_V2}/searchArtistV2"
API_SEARCH_ALBUM = f"{BASE_PATH_V2}/searchAlbumV2"

# 电源控制
API_GET_POWER_OPTION = f"{BASE_PATH_V2}/getPowerOption"
API_SET_POWER_OPTION = f"{BASE_PATH_V2}/setPowerOption"
POWER_TAG_POWEROFF = "poweroff"

# playMusic 的 type 参数: 0 = 播放队列 (1=收藏, 2=全部歌曲, ... 见 API 文档)
PLAY_MUSIC_TYPE_QUEUE = 0
# playMusic 的 playMode 参数: 0=列表循环, 1=单曲循环, 2=随机, 3=顺序播放
PLAY_MODE_SEQUENTIAL = 3

# 以下 API 在当前固件上返回 status=200 但不改变播放状态, 不使用
# API_PAUSE = f"{BASE_PATH_V1}/pause"           # v1 pause 无效
# API_STOP = f"{BASE_PATH_V1}/stop"             # v1 stop 无效

# ----- ControlCenter sendkey API (芝杜通用) -----
API_SENDKEY_PREFIX = BASE_PATH_CONTROL_CENTER

SENDKEY_VOLUME_UP = "Key.VolumeUp"
SENDKEY_VOLUME_DOWN = "Key.VolumeDown"
SENDKEY_MUTE = "Key.Mute"
SENDKEY_POWER_ON = "Key.PowerOn"
SENDKEY_POWER_OFF = "Key.PowerOn.Poweroff"

# sendkey 返回非 200 (805 无参数), 但设备真实生效的:
# Key.Play/Pause/Stop/Next/Previous → 805, 不支持
# Key.PowerOff / Key.Power → 805, 不支持
# Key.PowerOn.PowerOff → 805, 不支持
