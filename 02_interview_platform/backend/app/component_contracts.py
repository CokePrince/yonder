"""Wire contracts for native interview components."""
from jsonschema import Draft202012Validator

TEXT = {"type": "string", "minLength": 1, "maxLength": 10000}
LIST = {"type": "array", "items": TEXT, "maxItems": 100}
NUMBER = {"type": "number"}
def obj(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}

DATA = {
    "C02": obj({"title": TEXT, "text": TEXT}, ("title", "text")),
    "C04": obj({"asset_id": TEXT, "shape": {"enum": ["point", "box"]}, "x": NUMBER, "y": NUMBER, "width": NUMBER, "height": NUMBER}, ("asset_id", "shape", "x", "y", "width", "height")),
    "C05": obj({"choice": TEXT, "other_text": {"type": "string", "maxLength": 10000}}, ("choice",)),
    "C07b": obj({"reference": {"type": "string", "maxLength": 10000}, "dx": NUMBER, "dy": NUMBER, "unknown": {"type": "boolean"}}, ("reference", "dx", "dy", "unknown")),
    "C07m": {
        "type": "object",
        "properties": {
            "machine_type": TEXT,
            "type_title": TEXT,
            "model_id": TEXT,
            "model_title": TEXT,
            "photo_id": TEXT,
            "confirmed": {"type": "boolean"},
        },
        "required": [],
    },
    "C08": obj({"items": LIST}, ("items",)),
    "C09": obj({"left": TEXT, "right": TEXT, "selected_side": {"enum": ["left", "right"]}, "explanation": {"type": "string", "maxLength": 10000}}, ("left", "right")),
    "C10": obj({"groups": {"type": "array", "maxItems": 100, "items": obj({"name": TEXT, "items": LIST}, ("name", "items"))}, "ungrouped": LIST}, ("groups",)),
    "C11": obj({"asset_id": TEXT, "start_seconds": NUMBER, "end_seconds": NUMBER}, ("asset_id", "start_seconds", "end_seconds")),
    "C12": obj({"summary": {"type": "string", "maxLength": 10000}}, ("summary",)),
}
DATA["C07a"] = DATA["C04"]
ANNOTATION = {
    "asset_id": TEXT, "annotation_asset_id": TEXT, "source_asset_id": TEXT,
    "source_kind": {"enum": ["knowledge", "session"]},
    "strokes": {"type": "array", "minItems": 1, "maxItems": 200, "items": {
        "type": "array", "minItems": 1, "maxItems": 10000,
        "items": obj({"x": {"type": "number", "minimum": 0, "maximum": 1},
                      "y": {"type": "number", "minimum": 0, "maximum": 1}}, ("x", "y"))}},
}
for _id in ("C04", "C07a", "C07b"):
    _legacy = DATA[_id]
    DATA[_id] = {"type": "object", "anyOf": [_legacy, obj(ANNOTATION, tuple(ANNOTATION))], "required": []}
TRIGGERS = {"C02": ("T1", "T2"), "C03": ("T1",), "C04": ("T2",), "C05": ("T1",), "C06": ("T2",), "C07a": ("T2",), "C07b": ("T2",), "C07m": ("T2",), "C08": ("T2",), "C09": ("T1",), "C10": ("T1",), "C11": ("T2",), "C12": ("T2",)}
CONFIG_PROPERTIES = {"title": TEXT, "prompt": TEXT, "text": TEXT, "asset_id": TEXT, "options": LIST, "reference": TEXT, "items": LIST, "item_label": TEXT, "left": TEXT, "right": TEXT, "groups": LIST, "summary": TEXT}
CONFIG_FIELDS = {"C02": ("title", "text"), "C03": ("options",), "C04": ("asset_id",), "C05": ("options",), "C06": ("text",), "C07a": ("asset_id",), "C07b": ("reference",), "C07m": (), "C08": ("items", "item_label"), "C09": ("left", "right"), "C10": ("items", "groups"), "C11": ("asset_id",), "C12": ("summary",)}
COMPONENT_USES = {
    "C02": "记录并确认一段关键经历，title为动态大标题（经历主题），prompt为引导语，text为经历具体内容",
    "C03": "回顾话题并选择深入方向，title为动态大标题，prompt为引导语，options为话题候选项数组",
    "C04": "在图片或设备参考图上自由绘制标注部位，title为动态大标题，prompt为引导语（有知识库图库时可省去asset_id）",
    "C05": "从提及的内容中提炼候选项辅助选择，title为动态大标题，prompt为引导语，options为选项字符串数组",
    "C06": "语义核对确认，title为动态大标题，prompt为引导语，text为待核对理解表述",
    "C07a": "在设备参考图上自由圈选标注问题部位，title为动态大标题，prompt为引导语（系统自动匹配已确认机型图，可省去asset_id）",
    "C07b": "在实验台俯瞰图或图片上自由标注方向，title为动态大标题，prompt为引导语",
    "C07m": "确认受访者使用的设备/机型类别（候选项来自当前会话绑定的领域知识库），右上有切换按钮可切换机型，title为动态大标题，prompt为引导语",
    "C08": "整理或调整操作顺序、痛点或改进优先级排序，title为动态大标题，prompt为引导语，items为条目字符串数组，可选item_label自定义项名",
    "C09": "对比两种状态、模式或场景体验，title为动态大标题，prompt为引导语，left/right为对比观点字符串",
    "C10": "将原话体验条目归类，title为动态大标题，prompt为引导语，items为条目数组，可提供groups建议初始分类名",
    "C11": "选择媒体素材的关键时间片段，title为动态大标题，prompt为引导语，asset_id为媒体ID",
    "C12": "访谈收尾阶段展示全场体验与要点概览，title为动态总结大标题，prompt为引导语，summary为总结文本字符串",
}


def config_schema(component_id):
    allowed = set(CONFIG_FIELDS.get(component_id, ())) | {"title", "prompt"}
    schema = obj({k: v for k, v in CONFIG_PROPERTIES.items() if k in allowed},
                 ("options",) if component_id == "C05" else ())
    if component_id == "C05":
        schema["properties"]["options"] = {**LIST, "minItems": 1}
    return schema


def display_branches(component_ids, *, image_ids=(), media_ids=()):
    """The model and executor consume the same component config contract."""
    branches = []
    for cid in component_ids:
        config = config_schema(cid)
        assets = image_ids if cid in ("C04", "C07a") else media_ids if cid == "C11" else ()
        if assets:
            config["properties"]["asset_id"] = {"type": "string", "enum": list(assets)}
        branch = {"properties": {"component_id": {"const": cid},
                                  "trigger_type": {"enum": list(TRIGGERS[cid])}, "config": config}}
        if cid == "C05":
            branch["required"] = ["config"]
        branches.append(branch)
    return branches


def argument_feedback(component_id, quote_ids, *, schema=None):
    result = {"error": "invalid_component_arguments", "allowed_source_event_ids": quote_ids,
              "instruction": "按本轮工具Schema修正参数，仅引用列出的原话来源，再重试；不要声称已展示。"}
    if component_id in TRIGGERS:
        result.update(component_id=component_id, allowed_trigger_types=list(TRIGGERS[component_id]),
                      config_schema=config_schema(component_id))
    if schema:
        result["available_components"] = schema["properties"]["component_id"].get("enum", [])
    return result

def validate_config(component_id, config, state):
    Draft202012Validator(config_schema(component_id)).validate(config)
    if config.get("asset_id"):
        assets = state["images"] if component_id in ("C04", "C07a") else state["media"]
        is_kb = state.get("study", {}).get("knowledge_binding", {}).get("status") == "bound"
        if not is_kb and not any(a["asset_id"] == config["asset_id"] for a in assets):
            raise ValueError("asset unavailable")
    if component_id == "C05" and not config.get("options"):
        raise ValueError("candidate options required")

def validate_data(component_id, data, config, state, media_duration=None):
    Draft202012Validator(DATA[component_id]).validate(data)
    if component_id in ("C04", "C07a", "C07b") and "strokes" in data:
        if data["asset_id"] != data["annotation_asset_id"] or not any(a["asset_id"] == data["asset_id"] for a in state["images"]):
            raise ValueError("annotation image unavailable")
        if data["source_kind"] == "session" and not any(a["asset_id"] == data["source_asset_id"] for a in state["images"]):
            raise ValueError("source image unavailable")
        return
    if component_id in ("C04", "C07a"):
        if not any(a["asset_id"] == data["asset_id"] for a in state["images"]) or (config.get("asset_id") and config["asset_id"] != data["asset_id"]):
            raise ValueError("image unavailable")
        x,y,w,h = (data[k] for k in ("x", "y", "width", "height"))
        if not all(0 <= v <= 1 for v in (x,y,w,h)) or x+w > 1 or y+h > 1 or (data["shape"] == "point" and (w != 0 or h != 0)) or (data["shape"] == "box" and (w <= 0 or h <= 0)):
            raise ValueError("invalid region")
    if component_id == "C05" and (data["choice"] not in config.get("options", []) + ["other", "uncertain"] or (data["choice"] == "other" and not data.get("other_text", "").strip())):
        raise ValueError("invalid choice")
    if component_id == "C07b" and (not all(-1 <= data[k] <= 1 for k in ("dx", "dy")) or (not data["unknown"] and (not data["reference"].strip() or (data["dx"] == 0 and data["dy"] == 0)))):
        raise ValueError("invalid direction")
    if component_id == "C10":
        names = [group["name"].strip() for group in data["groups"]]
        items = [item for group in data["groups"] for item in group["items"]] + data.get("ungrouped", [])
        if any(not name for name in names) or len(names) != len(set(names)) or len(items) != len(set(items)):
            raise ValueError("duplicate group or item")
    if component_id == "C11":
        asset = next((a for a in state["media"] if a["asset_id"] == data["asset_id"]), None)
        if (not asset or (config.get("asset_id") and config["asset_id"] != data["asset_id"])
                or not media_duration or not 0 <= data["start_seconds"] < data["end_seconds"] <= media_duration(asset)):
            raise ValueError("invalid media selection")


def contract_result(component_id, data):
    if data.get("unknown") or data.get("choice") == "uncertain" or (component_id == "C08" and not data["items"]):
        return "unresolved"
    return "confirmed_intent"
