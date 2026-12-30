"""Convert MIoT Spec V2 into a small, typed capability list shared by the UI and dispatcher."""

import hashlib
import json
import math
import re
import time
from datetime import datetime

import requests
from vault import atomic

NAMES = {
    "on": "电源",
    "brightness": "亮度",
    "color-temperature": "色温",
    "color": "颜色",
    "mode": "模式",
    "temperature": "室温",
    "target-temperature": "目标温度",
    "relative-humidity": "湿度",
    "humidity": "湿度",
    "target-humidity": "目标湿度",
    "fan-level": "风速",
    "speed-level": "风速",
    "horizontal-swing": "左右扫风",
    "vertical-swing": "上下扫风",
    "swing": "摇头",
    "natural-wind": "自然风",
    "off-delay-time": "定时关闭",
    "sleep-mode": "睡眠",
    "sleep": "休眠",
    "motion-detection": "移动侦测",
    "motor-control": "开合控制",
    "current-position": "当前位置",
    "target-position": "目标位置",
    "pm2.5-density": "PM2.5",
    "pm25-density": "PM2.5",
    "filter-life-level": "滤芯寿命",
    "battery-level": "电量",
    "electric-power": "功率",
    "power": "功率",
    "power-consumption": "累计用电",
    "electricity": "电量",
    "voltage": "电压",
    "electric-current": "电流",
    "water-level": "水量",
    "status": "状态",
    "fault": "故障",
    "volume": "音量",
    "mute": "静音",
    "playing-state": "播放状态",
    "illumination": "光照",
    "contact-state": "门窗",
    "door-state": "门窗",
    "motion-state": "人体感应",
    "co2-density": "二氧化碳",
    "remaining-time": "剩余时间",
    "child-lock": "童锁",
    "start-sweep": "开始清扫",
    "start-cleaning": "开始清扫",
    "start-charge": "回充",
    "stop-sweeping": "停止清扫",
    "stop-sweep": "停止清扫",
    "pause-sweeping": "暂停清扫",
    "pause": "暂停",
    "play": "播放",
    "stop": "停止",
    "next": "下一首",
    "previous": "上一首",
    "start-sweeping": "开始清扫",
    "start-dust-collection": "集尘",
    "switch-status": "开关状态",
    "indicator-light": "指示灯",
    "eco": "节能",
    "uv": "紫外线",
    "alarm": "报警",
}
MODES = {
    "auto": "自动",
    "automatic": "自动",
    "cool": "制冷",
    "cooling": "制冷",
    "heat": "制热",
    "heating": "制热",
    "dry": "除湿",
    "dehumidification": "除湿",
    "fan": "送风",
    "fan only": "送风",
    "low": "低",
    "medium": "中",
    "high": "高",
    "silent": "静音",
    "sleep": "睡眠",
    "favorite": "最爱",
    "reading": "阅读",
    "night light": "夜灯",
    "computer": "电脑",
    "natural wind": "自然风",
    "open": "打开",
    "close": "关闭",
    "closed": "已关闭",
    "pause": "暂停",
    "paused": "暂停",
    "stop": "停止",
    "idle": "待机",
    "busy": "工作中",
    "charging": "充电中",
    "sweeping": "清扫中",
    "cleaning": "清扫中",
    "washing": "洗涤中",
    "finished": "完成",
    "completed": "完成",
    "off": "关闭",
    "on": "开启",
    "no faults": "正常",
    "normal": "正常",
    "returning": "回充中",
    "playing": "播放中",
}
UNITS = {
    "percentage": "%",
    "celsius": "℃",
    "fahrenheit": "℉",
    "kelvin": "K",
    "watt": "W",
    "watts": "W",
    "milliwatt": "mW",
    "kilowatt-hour": "kWh",
    "kwh": "kWh",
    "watt-hour": "Wh",
    "volt": "V",
    "ampere": "A",
    "lux": "lx",
    "ppm": "ppm",
    "microgram-per-cubic-meter": "μg/m³",
    "minute": "分钟",
    "hour": "小时",
    "second": "秒",
    "none": "",
}
TYPES = {
    "light": "灯光",
    "night-light": "灯光",
    "air-conditioner": "空调",
    "air-condition-outlet": "空调",
    "fan": "风扇",
    "air-purifier": "净化器",
    "air-fresh": "新风机",
    "humidifier": "加湿器",
    "dehumidifier": "除湿机",
    "outlet": "插座",
    "socket": "插座",
    "power-strip": "插座",
    "switch": "开关",
    "curtain": "窗帘",
    "window-opener": "窗帘",
    "vacuum": "扫地机",
    "vacuum-cleaner": "扫地机",
    "robot-cleaner": "扫地机",
    "speaker": "音箱",
    "television": "电视",
    "camera": "摄像头",
    "video-doorbell": "门铃",
    "sensor": "传感器",
    "magnet-sensor": "门窗",
    "contact-sensor": "门窗",
    "motion-sensor": "人体传感器",
    "temperature-humidity-sensor": "温湿度计",
    "environment-sensor": "环境监测",
    "air-monitor": "环境监测",
    "washer": "洗衣机",
    "lock": "门锁",
    "heater": "暖气",
    "gateway": "网关",
}
# Only named, typed properties can be written. No generic action passthrough.
WRITABLE = set(
    """on brightness color-temperature color mode target-temperature target-humidity fan-level
speed-level horizontal-swing vertical-swing swing natural-wind off-delay-time sleep-mode sleep
motion-detection motor-control target-position volume mute eco""".split()
)
PRIORITY = """on brightness target-temperature fan-level target-position mode color-temperature speed-level
motor-control volume temperature relative-humidity humidity electric-power power power-consumption status
current-position horizontal-swing vertical-swing target-humidity pm2.5-density filter-life-level battery-level""".split()
ACTIONS = {
    "扫地机": {
        "start-sweep",
        "start-sweeping",
        "start-cleaning",
        "stop-sweep",
        "stop-sweeping",
        "pause",
        "pause-sweeping",
        "start-charge",
        "stop",
    },
    "窗帘": {"open", "close", "pause", "stop"},
    "音箱": {"play", "pause", "next", "previous", "stop"},
    "电视": {"play", "pause", "next", "previous", "stop"},
}

# Only these ordinary lighting controls may run without an explicit user confirmation.
LIGHT_DIRECT = {"on", "brightness", "color-temperature", "color", "mode"}
LIGHT_SERVICES = {"light", "light-color", "light-v2", "light-color-v2", "night-light"}


def requires_confirm(device, prop):
    """Recompute the confirmation boundary from trusted device and property data."""
    return prop.get("type") == "action" or not (
        device.get("kind") == "灯光"
        and prop.get("key") in LIGHT_DIRECT
        and prop.get("service") in (None, *LIGHT_SERVICES)
    )


def clean(s, limit=28):
    return " ".join(str(s or "").split())[:limit]


def number(n):
    return type(n) in (float, int) and math.isfinite(n)


def key(*args):
    return hashlib.sha256(json.dumps(args).encode()).hexdigest()[:12]


def slug(urn):
    parts = str(urn).split(":")
    return parts[3] if len(parts) >= 4 else ""


def kind_of(urn, model):
    kind = slug(urn)
    if kind in TYPES:
        return TYPES[kind]
    for part in model.split("."):
        if part in TYPES:
            return TYPES[part]
        if part == "plug":
            return "插座"
    return "其他"


def capabilities(spec, kind):
    result = []
    for svc in spec.get("services", []):
        service = slug(svc.get("type"))
        if not service or service == "device-information":
            continue
        si = int(svc["iid"])
        for raw in svc.get("properties", []):
            k = slug(raw.get("type"))
            fmt, access = raw.get("format", ""), raw.get("access", [])
            if not k or fmt == "string" or not ({"read", "write"} & set(access)):
                continue
            if k not in NAMES and not raw["type"].startswith("urn:miot-spec-v2:"):
                continue
            p = dict(
                id=f"p{si}_{int(raw['iid'])}",
                key=k,
                label=NAMES.get(k, clean(raw.get("description") or k, 18)),
                read="read" in access,
                type="value",
                service=service,
            )
            unit = raw.get("unit") or ""
            if unit:
                p["unit"] = UNITS.get(unit.lower(), clean(unit, 10))
            if fmt == "bool":
                p["type"] = "bool"
            elif raw.get("value-list"):
                pairs = []
                for opt in raw["value-list"][:64]:
                    if number(opt.get("value")):
                        label = clean(opt.get("description"), 20) or str(opt["value"])
                        pairs.append([opt["value"], MODES.get(label.lower(), label)])
                if pairs:
                    p.update(type="enum", options=pairs)
            elif raw.get("value-range"):
                r = raw["value-range"]
                if len(r) == 3 and all(map(number, r)) and r[0] < r[1] and r[2] > 0:
                    p.update(type="number", bounds=r)
            unsafe = re.search(
                "lock|doorbell|alarm|gas-|security|safe-box", service + " " + slug(spec.get("type"))
            )
            if (
                "write" in access
                and not unsafe
                and kind != "门锁"
                and k in WRITABLE
                and p["type"] != "value"
                and service not in {"indicator-light", "night-light", "physical-controls-locked"}
                and not (kind == "摄像头" and k not in {"on", "sleep", "sleep-mode", "motion-detection"})
            ):
                p["write"] = True
                p["requiresConfirm"] = requires_confirm({"kind": kind}, p)
            if p["read"] or p.get("write"):
                result.append(p)
        for act in svc.get("actions", []):
            k = slug(act.get("type"))
            if not act.get("in") and k in ACTIONS.get(kind, set()):
                action = dict(
                    id=f"a{si}_{int(act['iid'])}",
                    label=NAMES.get(k, MODES.get(k, k)),
                    key=k,
                    type="action",
                    read=False,
                    write=True,
                    service=service,
                )
                action["requiresConfirm"] = True
                result.append(action)
    for p in result:
        if sum(q["label"] == p["label"] for q in result) > 1:
            for q in [q for q in result if q["label"] == p["label"]]:
                q["label"] += " " + q["id"][1:].split("_")[0]

    def order(p):
        if p["type"] == "action":
            return 2
        if p["key"] in PRIORITY:
            return PRIORITY.index(p["key"]) + (50 if p["key"] == "on" and not p.get("write") else 0)
        return 30 if p.get("write") else 40

    return sorted(result, key=order)[:32]


def load_spec(urn, cache):
    if not re.fullmatch(r"urn:[\w.-]+:device:[\w.:+-]{3,220}", urn):
        return {}
    path = cache / (key(urn) + ".json")
    if path.exists() and time.time() - path.stat().st_mtime < 30 * 86400:
        try:
            cached = json.loads(path.read_bytes())
            if cached.get("type") == urn:
                return cached
        except (OSError, ValueError, AttributeError):
            pass
    response = requests.get(
        "https://miot-spec.org/miot-spec-v2/instance",
        params={"type": urn},
        timeout=(4, 7),
        allow_redirects=False,
    )
    response.raise_for_status()
    data = response.json()
    if data.get("type") != urn or not data.get("services"):
        return {}
    atomic(path, response.content)
    return data


def validate(prop, val):
    if not prop.get("write"):
        return False
    match prop["type"]:
        case "action":
            return val is None
        case "bool":
            return type(val) is bool
        case "enum":
            return number(val) and any(val == v for v, _ in prop["options"])
        case "number":
            lo, hi, step = prop["bounds"]
            if not number(val) or not lo <= val <= hi:
                return False
            count = (val - lo) / step
            return abs(count - round(count)) < 1e-5
    return False


def method(did, prop):
    si, ix = map(int, prop["id"][1:].split("_"))
    return {"did": did, "siid": si, ("aiid" if prop["type"] == "action" else "piid"): ix}


class Energy:
    """Trapezoidal integration of sampled watts. Never extrapolate across offline gaps."""

    def __init__(self, saved):
        self.totals = {k: dict(v) for k, v in saved.items()}
        self.last = {}

    def update(self, device, now):
        did = device["id"]
        clock = datetime.fromtimestamp(now)
        date, month = clock.strftime("%Y%m%d"), clock.strftime("%Y%m")
        power = None
        for p in device["props"]:
            if (
                p["key"] in ("electric-power", "power")
                and number(p.get("value"))
                and p.get("unit") in ("W", "mW")
            ):
                power = max(0, p["value"]) / (1000 if p["unit"] == "mW" else 1)
                break
        device.pop("watts", None)
        if power is None and did not in self.totals:
            return
        rec = self.totals.setdefault(did, {})
        if rec.get("date") != date:
            rec.update(date=date, day=0)
        if rec.get("month") != month:
            rec.update(month=month, total=0)
        prev = self.last.pop(did, None)
        if device["online"] and power is not None:
            device["watts"] = round(power, 2)
            if prev and 0 < now - prev[0] <= 90 and prev[2] == date:
                added = (prev[1] + power) * (now - prev[0]) / 7200000
                rec["day"] += added
                rec["total"] += added
            self.last[did] = (now, power, date)
        device.update(day=round(rec["day"], 4), month=round(rec["total"], 4))
