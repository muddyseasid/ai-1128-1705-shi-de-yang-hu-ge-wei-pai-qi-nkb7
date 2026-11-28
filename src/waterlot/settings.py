from datetime import datetime

TITLE = '湿地养护割苇排期'
MODEL_LABEL = '极端随机树回归'
TARGET_NAME = '预计清运吨数'
CLASSIFIER = False
TARGET_MAX = 42
HIGH_FIRST = True
QUANTILE = None
EXPOSURE_LIMIT = 25.2
SIGNALS = (('reed_height', '苇高/cm', 25.0, 200.0), ('plot_area', '测绘面积/百㎡', 1.0, 68.0), ('surface_water', '积水深度/cm', 0.0, 42.0))
COHORTS = ('环湖浅滩', '上游缓冲带', '开放岸线')
CROSS_FIELDS = (0, 1)
MIN_GROUP = 6
CHANNELS = ('板车载重', '低扰动工位', '清运票额')
CHANNEL_LIMITS = (9, 8, 8)
CAPACITY_LABEL = '板车载重'
AREA_LIMIT = 2
MAX_AREA_SHARES = {}
DEFAULT_BUDGET = 19
HISTORIC_SNAPSHOT_HOURS = 5
EMBARGO_HOURS = 48
VALIDATION_START = datetime.fromisoformat('2026-09-16T00:00:00+00:00')
EVALUATION_END = datetime.fromisoformat('2026-10-10T00:00:00+00:00')
FREEZE = datetime.fromisoformat('2026-10-15T12:00:00+00:00')
