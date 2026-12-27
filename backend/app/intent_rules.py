"""Local parsing only. These rules never grant a capability or initiate an external call."""

import re
import unicodedata

CODE = re.compile(
    r"(?<![a-z0-9.-])\d{3}(?:-[a-z0-9]+)?(?![a-z0-9.-]|\s*(?:毫升|克|元|件|箱|瓶(?!装)|包(?!装)|个|单|抽|人|天|套|袋|台|块|%))",
    re.I,
)
SIZE = re.compile(r"(?<![\d.-])(\d+(?:\.\d+)?)\s*(毫升|ml|升|l|克|g|抽)(?![a-z])", re.I)
PACK = re.compile("补充装|泵装|瓶装|挤压瓶")
CLAUSE = re.compile(
    r"(?<!\d),|,(?!\d)|[，。；;！？\n]|(?=只查|只看|只要查)|然后|接着|再帮我|并且|但是"
)
NEGATIVE = re.compile(
    r"(?:不要|不用|不需要|别再|先别|无需|取消|跳过|暂不|不想|别帮我|不做|不查|不生成)"
)
ALIASES = {
    "products": ("厨房纸", "商品编号", "款式编号", "商品信息"),
    "mainImage": ("配图", "详情图", "详情页图片"),
    "commerce": ("经营概况", "运营概况", "店铺概览"),
    "personalShop": ("个人店订单", "待处理订单"),
    "tradeInbox": ("买家消息", "客户来信"),
    "finance": ("到账", "回款", "还差多少", "到期日", "欠款", "已收", "应该收"),
    "users": ("转岗", "换部门", "转部门", "离岗", "重设口令", "新同事", "离职交接"),
}


def normalize(text):
    return unicodedata.normalize("NFKC", text).strip().casefold()


def requested(text):
    """Return positive tasks and exclusions separately, including mixed clauses."""
    yes, no = [], []
    for clause in CLAUSE.split(text):
        match = NEGATIVE.search(clause)
        if match:
            yes.append(clause[: match.start()])
            no.append(clause[match.start() :])
        else:
            yes.append(clause)
    return "，".join(filter(None, yes)), "，".join(no)


def codes(text):
    text = re.sub(r"(?<![a-z0-9])sku(?=\d{3})", "sku ", normalize(text))
    return list(
        dict.fromkeys(
            m[0].upper()
            for m in CODE.finditer(text)
            if not re.search(
                r"(?:订单号?|客户号|工号|流水号|电话|数量|金额)\s*[:#]?\s*$",
                text[: m.start()],
            )
        )
    )


def size(text):
    match = SIZE.search(text)
    if not match:
        return None
    n, unit = match.groups()
    return n, {"毫升": "ml", "克": "g", "升": "l"}.get(unit.lower(), unit.lower())


def spec_matches(item, text):
    pack = PACK.search(text)
    return (not pack or pack[0] in item["spec"]) and (
        not size(text) or size(text) == size(item["spec"])
    )


def finance_text(text):
    text = normalize(text)
    text = re.sub("应该收|应到账|应回款|应该到账", "应收", text)
    text = re.sub("实际到账|实际收到|实到账|已到账|已回款|到账|回款|已收", "实收", text)
    text = re.sub(r"(应收|实收)(?:金额|款项|款)?\s*(?:为|是|了)?", r"\1", text)
    text = re.sub(
        r"(?<!\d)(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?(?!\d)",
        lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}",
        text,
    )
    if "到期" in text and not re.search("账龄|逾期", text):
        text += " 账龄"
    return text


def hr_answer(text):
    if "管理员" in text:
        return "管理员账号由平台负责人维护，人事不能查看、停用或更改管理员。"
    actions = [
        (
            "入职|新建|新同事|开户",
            "入职",
            "新建普通员工账号，核对所属部门与初始权限，知识库由管理员另行授权。",
        ),
        (
            "调岗|转岗|换部门|转部门",
            "调岗",
            "编辑所属部门并保存。原会话失效、原知识库授权清空，请管理员复核新岗位资料权限。",
        ),
        (
            "密码|重设口令",
            "重置密码",
            "核实员工身份后重置密码。通过私密渠道交付，不在聊天中发送密码。",
        ),
        (
            "离职|停用|离岗",
            "离职停用",
            "确认交接完成后停用账号，原登录会话会失效。保留记录，不要直接删除。",
        ),
    ]
    steps = []
    for pattern, label, detail in actions:
        match = re.search(pattern, text)
        if match:
            steps.append((match.start(), label, detail))
    if not steps:
        return "请说明需要办理入职、调岗、重置密码还是离职停用。未修改任何账号。"
    return "请在用户管理中核对并操作，未修改任何账号。\n" + "\n".join(
        f"{i}. {label}：{detail}"
        for i, (_, label, detail) in enumerate(sorted(steps), 1)
    )
