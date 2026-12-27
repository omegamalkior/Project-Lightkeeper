"""Corrections for the running client, through its own call for them (PlayerAvatar.Hotfix, Account.Hotfix).

The client runs what it gets there: base64 of 16 bytes (a checksum it does not look at) and a marshalled code object. Its Python
(3.11) refuses to compile text ("Please compile the script in advance"), and it has its own numbers for the instructions. They
come from the user's copy of the game: runtime/opmap.json (tools/opmap.py). Without that file nothing is sent.
Only for small things that no message or property can do; each one is written out here."""
import base64
import json
import marshal
import os

import gate

OPMAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime", "opmap.json")


LONG_TIME_OPEN = "TID_GameEvent_PY_All_LongTimeOpen"  # "Long term": the client's own text, which some events have, in all its languages
COMPARE = {"==": 2, "!=": 3}
STACK = 12


class Code(bytes):
    """A marshalled code object, as a constant of another one."""


def function(table, name, arguments, *instructions, values=()):
    """A code object as CPython 3.11 marshals it. instructions: (name, argument), where the argument is the constant, name or variable
    itself, and for a jump the text of the label (a text on its own) to go to. values: the other variables besides the arguments."""
    numbers = {name: int(number, 16) for number, name in table["opnames"].items()}
    caches = {int(number, 16): count for number, count in table["caches"].items()}
    consts, names, variables = [], [], [*arguments, *values]

    def index(items, item):
        if not any(type(old) is type(item) and old == item for old in items):
            items.append(item)
        return next(i for i, old in enumerate(items) if type(old) is type(item) and old == item)
    places, at, lines = {}, 0, []
    for line in instructions:
        if isinstance(line, str):
            places[line] = at
            continue
        at += 1 + caches.get(numbers[line[0]], 0)
        lines.append((at, *line))
    text = b""
    for after, instruction, argument in lines:
        if instruction == "LOAD_CONST":
            argument = index(consts, argument)
        elif instruction in ("LOAD_FAST", "STORE_FAST"):
            argument = variables.index(argument)
        elif instruction == "COMPARE_OP":
            argument = COMPARE[argument]
        elif "JUMP" in instruction:
            argument = places[argument] - after
        elif isinstance(argument, str):
            argument = index(names, argument)
        text += bytes([numbers[instruction], argument]) + bytes(2 * caches.get(numbers[instruction], 0))

    def dump(value):
        return bytes(value) if isinstance(value, Code) else marshal.dumps(value, 2)

    def number(value):
        return value.to_bytes(4, "little")
    flags = 3 if variables else 0  # CO_OPTIMIZED | CO_NEWLOCALS
    return Code(b"c" + number(len(arguments)) + number(0) * 2 + number(STACK) + number(flags) + dump(text) +
                b"(" + number(len(consts)) + b"".join(map(dump, consts)) + dump(tuple(names)) + dump(tuple(variables)) +
                dump(b"\x20" * len(variables)) + dump("lightkeeper") + dump(name) * 2 + number(1) + dump(b"") * 2)


def call(method, *arguments, count=None):
    """A method of what is on the stack. count: how many arguments these instructions make, if it is not one each."""
    count = len(arguments) if count is None else count
    return [("LOAD_METHOD", method), *arguments, ("PRECALL", count), ("CALL", count)]


def replace(table, module, owner, name, new, package="NewGUI.GUIView.GachaUI"):
    """The function `name` of a module (of the draws' screen), or of its class `owner`, becomes `new`; the old one is its last argument."""
    return function(table, "<module>", (), ("RESUME", 0), ("LOAD_CONST", 0), ("LOAD_CONST", (module,)), ("IMPORT_NAME", package),
                    ("IMPORT_FROM", module), *([("LOAD_ATTR", owner)] if owner else []), ("STORE_NAME", "owner"), ("POP_TOP", 0),
                    ("LOAD_NAME", "owner"), ("LOAD_ATTR", name), ("BUILD_TUPLE", 1), ("LOAD_CONST", new), ("MAKE_FUNCTION", 1),
                    ("LOAD_NAME", "owner"), ("STORE_ATTR", name), ("LOAD_CONST", None), ("RETURN_VALUE", 0))


def opnames():
    """The user's table of the instructions, or None."""
    try:
        with open(OPMAP, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return None


def prices(leaves):
    """Goods that the client would sell for money cost Lumia Leaves: {its number for them: how many}.

    UIRechargeUtils.GetRechargeData, what there is to know about them:
        def goods(key, old):
            return GOODS.get(key) or old(key)

    The client writes "currency_name currency" on the button. It only sells what has a productID, which nobody but the server gets to see."""
    table = opnames()
    if not table or not leaves:
        return []
    known = {key: {"productID": "lightkeeper." + key, "currency": str(number), "currency_name": "Lumia Leaf", "kind": "Normal"}
             for key, number in leaves.items()}
    goods = function(table, "goods", ("key", "old"), ("RESUME", 0), ("LOAD_CONST", known), *call("get", ("LOAD_FAST", "key")),
                     ("JUMP_IF_TRUE_OR_POP", "end"), ("PUSH_NULL", 0), ("LOAD_FAST", "old"), ("LOAD_FAST", "key"), ("PRECALL", 1), ("CALL", 1),
                     "end", ("RETURN_VALUE", 0))
    return [replace(table, "UIRechargeUtils", None, "GetRechargeData", goods, package="Core.UI")]


GHOST_LOWER = 89  # how far the bubble of Zev is below where the client puts that of a Ghost: right above his name, as in the recording
MINUS = 10  # BINARY_OP


def ghost_bubble(images):
    """The pictures that only Zev shows are in the bubble of a Ghost, with the green frame and beside him, not in that of a player.

    NpcTalkBubbleUI.RefreshData, what a bubble looks like:
        def bubble(self, data, old):
            if data.get("image") in IMAGES:
                data["exData"] = {"bubbleType": 1}  # Ghost
                data["offset"] = None  # a used bubble is moved over his head after this, as for a player
                self.setPosition(self.basePosition)  # and a new one before
                self.setPositionY(self.getPositionY() - GHOST_LOWER)
            old(self, data)

    By itself the client only asks for this one in an effect of a skill (CreateTalkBubble), and for text."""
    table = opnames()
    if not table:
        return []
    bubble = function(
        table, "bubble", ("self", "data", "old"), ("RESUME", 0), ("LOAD_FAST", "data"), *call("get", ("LOAD_CONST", "image")),
        ("LOAD_CONST", tuple(images)), ("CONTAINS_OP", 0), ("POP_JUMP_FORWARD_IF_FALSE", "end"),
        ("LOAD_CONST", {"bubbleType": 1}), ("LOAD_FAST", "data"), ("LOAD_CONST", "exData"), ("STORE_SUBSCR", 0),
        ("LOAD_CONST", None), ("LOAD_FAST", "data"), ("LOAD_CONST", "offset"), ("STORE_SUBSCR", 0),
        ("LOAD_FAST", "self"), *call("setPosition", ("LOAD_FAST", "self"), ("LOAD_ATTR", "basePosition"), count=1), ("POP_TOP", 0),
        ("LOAD_FAST", "self"), *call("setPositionY", ("LOAD_FAST", "self"), *call("getPositionY"), ("LOAD_CONST", GHOST_LOWER),
                                     ("BINARY_OP", MINUS), count=1), ("POP_TOP", 0),
        "end", ("PUSH_NULL", 0), ("LOAD_FAST", "old"), ("LOAD_FAST", "self"), ("LOAD_FAST", "data"), ("PRECALL", 2), ("CALL", 2), ("RETURN_VALUE", 0))
    return [replace(table, "NpcTalkBubbleUI", "NpcTalkBubbleUI", "RefreshData", bubble, package="NewGUI.GUIView.NameBarUI")]


def long_term(pool):
    """For one pool of the draws that never closes: no countdown and no dates.

    GachaUtil.GetPoolRemindTimeStr, the time that is left:
        def label(pool, old):
            return (LONG_TIME_OPEN, {}) if pool == POOL else old(pool)

    DetailTitleItemUI.SetData, the text of DETAILS. Its first line only says when the draws start and end; the label keeps it with the
    names of the parts of the dates. A language where they are elsewhere keeps the whole text:
        def details(self, data, old):
            old(self, data)
            if data["poolID"] == POOL:
                first, line, rest = self.txtContent.getString().partition("\\n")
                if "{end_year}" in first and rest and "{" not in rest:
                    self.txtContent.setStringEx(rest)
                    self.setContentHeight(self.txtContent.getVirtualRendererSize().height + 122)  # as SetData does

    GachaRuleUI.SwitchPool, the line above the draw history, which has the same dates:
        def history(self, pool, old):
            old(self, pool)
            if pool == POOL:
                self["PanelMove.TxtDepict"].setStringByKey(LONG_TIME_OPEN)"""
    table = opnames()
    if not table:
        return []
    otherwise, end = ("POP_JUMP_FORWARD_IF_FALSE", "end"), ["end", ("LOAD_CONST", None), ("RETURN_VALUE", 0)]
    this_pool = [("LOAD_CONST", pool), ("COMPARE_OP", "=="), otherwise]
    text = [("LOAD_FAST", "self"), ("LOAD_ATTR", "txtContent")]

    def old(argument):
        return [("RESUME", 0), ("PUSH_NULL", 0), ("LOAD_FAST", "old"), ("LOAD_FAST", "self"), ("LOAD_FAST", argument), ("PRECALL", 2), ("CALL", 2),
                ("POP_TOP", 0)]
    label = function(table, "label", ("pool", "old"), ("RESUME", 0), ("LOAD_FAST", "pool"), *this_pool,
                     ("LOAD_CONST", LONG_TIME_OPEN), ("BUILD_MAP", 0), ("BUILD_TUPLE", 2), ("RETURN_VALUE", 0),
                     "end", ("PUSH_NULL", 0), ("LOAD_FAST", "old"), ("LOAD_FAST", "pool"), ("PRECALL", 1), ("CALL", 1), ("RETURN_VALUE", 0))
    details = function(
        table, "details", ("self", "data", "old"), *old("data"), ("LOAD_FAST", "data"), ("LOAD_CONST", "poolID"), ("BINARY_SUBSCR", 0), *this_pool,
        *text, *call("getString"), *call("partition", ("LOAD_CONST", "\n")),
        ("UNPACK_SEQUENCE", 3), ("STORE_FAST", "first"), ("STORE_FAST", "line"), ("STORE_FAST", "rest"),
        ("LOAD_CONST", "{end_year}"), ("LOAD_FAST", "first"), ("CONTAINS_OP", 0), otherwise, ("LOAD_FAST", "rest"), otherwise,
        ("LOAD_CONST", "{"), ("LOAD_FAST", "rest"), ("CONTAINS_OP", 1), otherwise,
        *text, *call("setStringEx", ("LOAD_FAST", "rest")), ("POP_TOP", 0),
        ("LOAD_FAST", "self"), ("LOAD_METHOD", "setContentHeight"), *text, *call("getVirtualRendererSize"), ("LOAD_ATTR", "height"),
        ("LOAD_CONST", 122), ("BINARY_OP", 0), ("PRECALL", 1), ("CALL", 1), ("POP_TOP", 0), *end, values=("first", "line", "rest"))
    history = function(
        table, "history", ("self", "pool", "old"), *old("pool"), ("LOAD_FAST", "pool"), *this_pool,
        ("LOAD_FAST", "self"), ("LOAD_CONST", "PanelMove.TxtDepict"), ("BINARY_SUBSCR", 0),
        *call("setStringByKey", ("LOAD_CONST", LONG_TIME_OPEN)), ("POP_TOP", 0), *end)
    return [replace(table, "GachaUtil", None, "GetPoolRemindTimeStr", label),
            replace(table, "GachaRuleUI", "DetailTitleItemUI", "SetData", details),
            replace(table, "GachaRuleUI", "GachaRuleUI", "SwitchPool", history)]


def send(session, bodies):
    if not bodies:
        session.log("runtime/opmap.json is missing (tools/opmap.py makes it): the client keeps its own text")
    for body in bodies:  # one by one: one that fails does not stop the others
        session.entity_call("Hotfix", [[base64.b64encode(bytes(16) + body).decode()]], eid=session.avatar_id)
