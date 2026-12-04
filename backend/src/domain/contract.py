"""Input contract for 影偶彩条投影定位复排."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-shadow-puppet-autocorr'
TITLE = '影偶彩条投影定位复排'
METHOD = '空间循环自相关特征'
TEAM = '澄幕影偶剧团三位巡演灯光师和两块标尺幕布'
WORKFLOW = '跨场地复排时沿校准圆环采集色带亮度。灯光师需要区分幕面整体平移、重复间距走样和曝光不足，单点峰值随投射起点变化，也不能识别非对称定位标。'
DOWNSTREAM = '交接不依赖圆环起点的色带指纹、定位标偏移和按剧场场次去重的重排工单。'
RESOURCE = 'shadow-stripe-calibrations'
SAMPLE_FILE = 'chengmu-stripe-rehearsal-14.json'
MIN_ROWS = 35


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    venue: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    cue: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    phase_index: int = Field(ge=0, le=11)
    expected_period: int = Field(ge=2, le=6)
    luma01: float = Field(ge=0, le=255)
    luma02: float = Field(ge=0, le=255)
    luma03: float = Field(ge=0, le=255)
    luma04: float = Field(ge=0, le=255)
    luma05: float = Field(ge=0, le=255)
    luma06: float = Field(ge=0, le=255)
    luma07: float = Field(ge=0, le=255)
    luma08: float = Field(ge=0, le=255)
    luma09: float = Field(ge=0, le=255)
    luma10: float = Field(ge=0, le=255)
    luma11: float = Field(ge=0, le=255)
    luma12: float = Field(ge=0, le=255)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    min_repeat: float = Field(0.62, ge=0.45, le=0.8)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows


RULE = {"metric": 'holdout_period_accuracy', "operator": '>=', "threshold": 0.80,
        "success_action": 'release_shadow_stripe_reset_cards', "fallback_action": 'repeat_shadow_calibration_capture'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value >= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
