"""pytest 全局配置：加载 Home Assistant 测试插件，并允许加载 custom_components 里的集成."""
from collections.abc import Iterator
from pathlib import Path
import shutil
import sys
import tempfile

import pytest

# HA 依赖 Linux 专有模块（fcntl），Windows 上无法加载该插件
if sys.platform != "win32":
    pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(request):
    """让每个涉及 HA 的测试自动加载本仓库的 custom_components."""
    if sys.platform != "win32":
        enable_custom_integrations = request.getfixturevalue(
            "enable_custom_integrations"
        )
        yield enable_custom_integrations
    else:
        yield


@pytest.fixture
def work_tmp_path() -> Iterator[Path]:
    """在仓库内创建可写临时目录 (Windows 沙箱的 pytest tmp_path 可能无权限)."""
    path = Path(
        tempfile.mkdtemp(prefix="_eversolo_tmp_", dir=Path(__file__).resolve().parent)
    )
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
