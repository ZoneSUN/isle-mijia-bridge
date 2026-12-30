"""Opt-in, memory-only devices. No network, login or shared state with the real adapter."""

from devices import NAMES


def prop(k, value, choices=None, unit=""):
    p = dict(key=k, label=NAMES.get(k, k), type="value", read=True, value=value, unit=unit)
    if choices == "action":
        p.update(type="action", read=False, write=True)
    elif type(value) is bool and choices is not False:
        p.update(type="bool", write=True)
    elif isinstance(choices, str):
        p.update(type="enum", options=list(enumerate(choices.split())), write=True)
    elif choices:
        p.update(type="number", bounds=choices, write=True)
    return p


class Demo:
    demo, account = True, "demo"
    homes = [dict(id="main", name="我的家"), dict(id="flat", name="小公寓")]
    scenes = [
        dict(home="main", id="s1", name="观影时光"),
        dict(home="main", id="s2", name="全屋关灯"),
        dict(home="main", id="s3", name="清凉一下"),
        dict(home="flat", id="s4", name="晚安"),
    ]

    def __init__(self):
        self.devices = []

        def add(name, kind, room, *props, home="main", **more):
            for idx, p in enumerate(props):
                p["id"] = ("a" if p["type"] == "action" else "p") + "2_" + str(idx + 1)
            d = dict(
                home=home,
                id=f"d{len(self.devices)}",
                name=name,
                kind=kind,
                room=room,
                online=True,
                model="demo." + str(len(self.devices)),
                props=list(props),
            )
            self.devices.append(dict(d, **more))

        def power(v):
            return prop("on", v)

        add(
            "客厅主灯",
            "灯光",
            "客厅",
            power(True),
            prop("brightness", 80, [1, 100, 1], "%"),
            prop("color-temperature", 4000, [2700, 6500, 1], "K"),
            prop("mode", 0, "明亮 阅读 夜灯"),
            prop("color", 16756281, [0, 16777215, 1]),
        )
        add(
            "变频空调",
            "空调",
            "客厅",
            power(True),
            prop("target-temperature", 26, [16, 30, 0.5], "℃"),
            prop("mode", 1, "自动 制冷 制热 除湿 送风"),
            prop("fan-level", 0, "自动 低 中 高"),
            prop("horizontal-swing", False),
            prop("vertical-swing", True),
            prop("temperature", 26.5, unit="℃"),
        )
        add(
            "电脑插座",
            "插座",
            "书房",
            power(True),
            prop("electric-power", 186, unit="W"),
            prop("power-consumption", 57.65, unit="kWh"),
            watts=186,
            day=1.26,
            month=32.91,
        )
        add(
            "循环风扇",
            "风扇",
            "卧室",
            power(False),
            prop("fan-level", 3, [1, 4, 1], "档"),
            prop("swing", True),
            prop("mode", 0, "直吹 自然风 睡眠"),
            prop("off-delay-time", 0, [0, 480, 30], "分钟"),
        )
        add(
            "温湿度计",
            "温湿度计",
            "卧室",
            prop("temperature", 26.5, unit="℃"),
            prop("relative-humidity", 58, unit="%"),
            prop("battery-level", 82, unit="%"),
        )
        add(
            "空气净化器",
            "净化器",
            "客厅",
            power(True),
            prop("mode", 0, "自动 睡眠 最爱"),
            prop("pm2.5-density", 12, unit="μg/m³"),
            prop("filter-life-level", 80, unit="%"),
        )
        add(
            "落地窗帘",
            "窗帘",
            "客厅",
            prop("target-position", 55, [0, 100, 1], "%"),
            prop("motor-control", 2, "打开 关闭 暂停"),
        )
        add(
            "扫拖机器人",
            "扫地机",
            "客厅",
            prop("battery-level", 76, unit="%"),
            prop("status", 0, "待机 清扫中 暂停 回充中"),
            *[prop(k, None, "action") for k in ["start-sweep", "pause", "start-charge"]],
        )
        self.devices[-1]["props"][1].pop("write")
        add(
            "小爱音箱",
            "音箱",
            "卧室",
            prop("volume", 20, [0, 100, 1], "%"),
            prop("mute", False),
            prop("play", None, "action"),
            prop("pause", None, "action"),
        )
        add("玄关摄像头", "摄像头", "玄关", power(True), prop("sleep", False), online=False)
        add("加湿器", "加湿器", "卧室", power(True), prop("target-humidity", 55, [30, 80, 5], "%"))
        add(
            "书桌插座",
            "插座",
            "书房",
            power(True),
            prop("electric-power", 65, unit="W"),
            watts=65,
            day=0.45,
            month=10.21,
        )
        add("床头灯", "灯光", "卧室", power(True), prop("brightness", 50, [1, 100, 1], "%"), home="flat")
        add("暖气控制器", "暖气", "卧室", power(False),
            prop("target-temperature", 20, [5, 35, 1], "℃"))
        add("未知设备", "其他", "储物间", power(False), prop("mode", 0, "自动 手动"))

    def poll(self):
        return ""

    def close(self):
        pass

    def execute(self, device, prop, value):
        if not prop:
            if device["id"] in ("s2", "s4"):
                for d in self.devices:
                    if d["home"] == device["home"] and d["kind"] == "灯光":
                        d["props"][0]["value"] = False
            elif device["id"] == "s1":
                self.devices[0]["props"][0]["value"] = True
                self.devices[0]["props"][1]["value"] = 15
            else:
                self.devices[1]["props"][0]["value"] = True
                self.devices[1]["props"][1]["value"] = 24
        elif prop["type"] != "action":
            prop["value"] = value
            if device["kind"] == "插座":
                device["watts"] = {"d2": 186, "d11": 65}[device["id"]] if value else 0
                device["props"][1]["value"] = device["watts"]
        elif device["kind"] == "扫地机":
            device["props"][1]["value"] = {"start-sweep": 1, "pause": 2, "start-charge": 3}[prop["key"]]
