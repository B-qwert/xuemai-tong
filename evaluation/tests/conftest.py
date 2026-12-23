"""让 evaluation 下的测试无需安装额外包即可导入 xuemai_eval。"""

from __future__ import annotations

import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))
