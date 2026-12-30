"""Versioned composition rules. Persist resolved scenes so retries reuse the same plan."""

import re

HAIR = [
    (
        "上方两行直述目标人群的洗护需求，中部一瓶正面直立，占高度52%，下方三列并排短利益。禁止标注包装细节。",
        "三项洗护利益，非包装参数",
        ["底部左列", "底部中列", "底部右列"],
    ),
    (
        "明亮阳光水面俯拍。必须完整呈现图1的整瓶商品，占画高58%，瓶顶朝左上，瓶底朝右下，倾斜25度，周围斜向白色泡沫。绝不可用凝露或气泡代替商品。标题在顶部。三个深色透明圆形气泡金色细边，内置大字与小字。",
        "三项利益各用一个大字和短解释",
        ["瓶肩右上气泡内", "瓶身左侧气泡内", "瓶底右下气泡内"],
    ),
    (
        "无瓶。上方留景，标题置于浅色细纹纸面，以下严格四行等高对齐。每行左侧实拍对应困扰的微距照片，右侧第一行深色大字写困扰，第二行淡金色衬底写方案。",
        "四组困扰与对应方案，标题用从困扰到选择",
        ["第一行", "第二行", "第三行", "第四行"],
    ),
    (
        "无瓶。左侧一位自然抓拍的成年女性，皮肤和发丝真实，人物是完整主体。右侧两列竖排大标题，下部用三组小字表现不同时刻。",
        "使用场景与体验",
        ["左下", "下方中央", "右下"],
    ),
    (
        "无瓶。深色背景，两股有银色和暖色轮廓光的水流对角交汇，细泡微距，标题居上，两个成分名和短说明大号错位排印。",
        "两种清洁成分与用途",
        ["左上水流旁", "右下水流旁"],
    ),
    (
        "无瓶。明亮冰蓝浅底，一整束真实乌黑亮泽的发丝呈纵向S形贯穿画面，黑发与浅色背景强烈对比，少量水珠。顶部两行标题，三条细金折线连接发丝上中下三处金色圆点，成分名大字，作用另起一行。",
        "三种调理成分与作用",
        ["左上", "右中", "左下"],
    ),
    (
        "右侧完整单瓶直立，左侧由上至下三层石阶，各放一种对应香调原料静物，三组字紧邻对应实物。顶部大标题突出香气。",
        "前中后调与香材",
        ["左上阶", "左中阶", "左下阶"],
    ),
]


def directions(detail):
    if detail.get("layout") != "haircare":
        return ""
    return (
        "锁定洗护七屏，优先于参考图。各屏scene只写光线、材质、环境，不另设主体或文字。严格按以下数量返回labels，每组用短词｜短说明。禁止药物暗示、浓度或强度推断。\n"
        + "\n".join(
            f"{i}. {scene} {len(slots)}组{topic}"
            for i, (scene, topic, slots) in enumerate(HAIR, 1)
        )
    )


def reviewed_subtitle(copy, source):
    # Drop optional copy instead of inventing a new audience or biological effect.
    if any(
        term in copy and term not in source
        for term in ("敏感", "毛囊", "药用", "防脱", "生发", "止痒", "去屑")
    ):
        return ""
    return copy


def check_plan(detail, source):
    for i, page in enumerate(detail["pages"]):
        page["copy"] = reviewed_subtitle(page["copy"], source)
        if detail.get("layout") == "haircare":
            scene, topic, slots = HAIR[i]
            if len(page["labels"]) != len(slots):
                raise ValueError(f"第{i + 1}屏需要{len(slots)}组{topic}，未提交生图")
            for label, pos in zip(page["labels"], slots):
                label["position"] = pos
            # Use the fixed scene for product-critical panels, even if the planner changed subjects.
            page["scene"] = scene + (page["scene"] if i in (0, 3, 6) else "")
        copy = " ".join(
            [page["title"], page["copy"], *(v["text"] for v in page["labels"])]
        )
        for phrase in re.findall(
            r"敏感|毛囊|药用|防脱|生发|止痒|去屑|对症下药|药到病除|根治|治愈|高浓度|医用级|临床验证|\d+(?:\.\d+)?\s*(?:%|％|小时)",
            copy,
        ):
            if phrase not in source:
                raise ValueError(f"第{i + 1}屏存在无依据的表述「{phrase}」，未提交生图")
