from __future__ import annotations
import re
from typing import Any, Dict, List, Text, Optional, Tuple

from rasa_sdk import Action, Tracker
from rasa_sdk.executor import CollectingDispatcher
from rasa_sdk.types import DomainDict
from rasa_sdk.events import SlotSet

MENU: Dict[str, List[Dict[str, Any]]] = {
    "主食面食": [
        {"name": "牛肉面", "price": 18, "tag": "招牌"},
        {"name": "番茄鸡蛋面", "price": 15, "tag": "清爽"},
        {"name": "酸辣粉", "price": 14, "tag": "酸辣"},
        {"name": "杂酱面", "price": 16, "tag": "经典"},
        {"name": "油泼面", "price": 17, "tag": "香辣"},
        {"name": "馄饨面", "price": 16, "tag": "暖胃"},
        {"name": "肥肠面", "price": 22, "tag": "重口"},
    ],
    "中式盖饭": [
        {"name": "鸡腿饭", "price": 22, "tag": "热销"},
        {"name": "宫保鸡丁饭", "price": 24, "tag": "下饭"},
        {"name": "鱼香肉丝饭", "price": 23, "tag": "经典"},
        {"name": "青椒肉丝饭", "price": 21, "tag": "家常"},
        {"name": "红烧牛肉饭", "price": 28, "tag": "足量"},
        {"name": "土豆丝盖饭", "price": 16, "tag": "素食"},
        {"name": "梅菜扣肉饭", "price": 26, "tag": "浓香"},
    ],
    "西式简餐": [
        {"name": "汉堡", "price": 18, "tag": "快捷"},
        {"name": "奥尔良烤翅", "price": 20, "tag": "人气"},
        {"name": "意式肉酱面", "price": 25, "tag": "浓郁"},
        {"name": "炸鸡块", "price": 16, "tag": "酥脆"},
        {"name": "牛肉披萨", "price": 39, "tag": "分享"},
        {"name": "热狗", "price": 12, "tag": "轻食"},
    ],
    "饮品": [
        {"name": "珍珠奶茶", "price": 12, "tag": "甜饮"},
        {"name": "可乐", "price": 5, "tag": "冰爽"},
        {"name": "柠檬水", "price": 8, "tag": "解腻"},
        {"name": "橙汁", "price": 9, "tag": "果香"},
        {"name": "冰红茶", "price": 6, "tag": "清凉"},
        {"name": "拿铁咖啡", "price": 16, "tag": "提神"},
    ],
    "小吃": [
        {"name": "薯条", "price": 10, "tag": "酥脆"},
        {"name": "鸡米花", "price": 13, "tag": "热销"},
        {"name": "炸年糕", "price": 11, "tag": "软糯"},
        {"name": "香酥地瓜条", "price": 12, "tag": "香甜"},
    ],
}

CATEGORY_ALIASES = {
    "主食": "主食面食", "面食": "主食面食", "主食面食": "主食面食", "面条": "主食面食",
    "中式": "中式盖饭", "盖饭": "中式盖饭", "米饭": "中式盖饭", "中式盖饭": "中式盖饭",
    "西式": "西式简餐", "西餐": "西式简餐", "汉堡": "西式简餐", "西式简餐": "西式简餐",
    "饮料": "饮品", "喝的": "饮品", "饮品": "饮品",
    "小吃": "小吃", "小食": "小吃", "炸物": "小吃",
}

CN_NUM = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10
}


def parse_replace(text: str):
    if not any(k in text for k in ["换成", "换为", "改成", "改为"]):
        return None
    m = re.search(r"(?:把|将)?(.+?)(?:换成|换为|改成|改为)(.+)", text)
    if not m:
        return None
    old_part = m.group(1)
    new_part = m.group(2)

    # 复用全局菜品库+别名
    food_map = all_foods()
    alias = {
        "鸡翅": "奥尔良烤翅", "烤翅": "奥尔良烤翅", "奥尔良鸡翅": "奥尔良烤翅",
        "炸鸡": "炸鸡块", "鸡块": "炸鸡块",
        "奶茶": "珍珠奶茶", "咖啡": "拿铁咖啡",
        "披萨": "牛肉披萨", "拉面": "牛肉面",
        "地瓜条": "香酥地瓜条", "扣肉饭": "梅菜扣肉饭",
        "鸡丁饭": "宫保鸡丁饭", "杂酱拌面": "杂酱面"
    }

    def find_food_inner(t):
        # 长优先匹配
        all_names = sorted(list(food_map.keys()) + list(alias.keys()), key=len, reverse=True)
        for name in all_names:
            if name in t:
                return alias.get(name, name)
        return None

    old_food = find_food_inner(old_part)
    new_food = find_food_inner(new_part)
    if not old_food or not new_food:
        return None
    # 提取数量
    qty_match = re.search(r"(\d+|一|两|三|四|五|六|七|八|九|十)", old_part)
    qty = normalize_quantity(qty_match.group(1)) if qty_match else 1
    # 提取尺寸
    size = "标准份"
    if any(k in new_part for k in ["小份", "小杯", "小"]):
        size = "小份"
    elif any(k in new_part for k in ["大份", "大杯", "大", "加大"]):
        size = "大份"
    return old_food, new_food, qty, size

def replace_cart_food(cart: list, old_food: str, new_food: str, qty: int, size: str = "标准份") -> str:
    if not cart:
        return "当前购物车为空，无法替换餐品"
    left = qty
    removed = False
    for idx in range(len(cart)-1, -1, -1):
        item = cart[idx]
        if item["food"] != old_food:
            continue
        item_qty = item["quantity"]
        if item_qty > left:
            item["quantity"] -= left
            removed = True
            break
        left -= item_qty
        cart.pop(idx)
        removed = True
        if left <= 0:
            break
    if not removed:
        return f"购物车未找到 {old_food}，替换失败"
    # 添加新餐品
    exist = False
    for item in cart:
        if item["food"] == new_food and normalize_size(item.get("size")) == normalize_size(size):
            item["quantity"] += qty
            exist = True
            break
    if not exist:
        cart.append({"food": new_food, "quantity": qty, "size": normalize_size(size)})
    # 统一使用 format_cart 格式化，保证价格逻辑一致
    return f"✅ 已完成替换：移除{qty}份{old_food}，新增{qty}份{normalize_size(size)} {new_food}\n当前购物车：\n{format_cart(cart)}"

def all_foods() -> Dict[str, Dict[str, Any]]:
    return {item["name"]: item for foods in MENU.values() for item in foods}


def normalize_quantity(value: Any) -> int:
    if value is None or value == "":
        return 1

    text = str(value).strip()
    for unit in ["份", "杯", "碗", "个", "只", "块"]:
        text = text.replace(unit, "")

    if text.isdigit():
        return max(1, int(text))

    if text in CN_NUM:
        return CN_NUM[text]

    return 1

def extract_quantity_from_text(text: str) -> int:
    m = re.search(
        r"(\d+|一|二|两|三|四|五|六|七|八|九|十|十一|十二|十三|十四|十五|十六|十七|十八|十九|二十|三十)\s*(份|杯|碗|个|只|块|对|根)?",
        text or ""
    )
    return normalize_quantity(m.group(1)) if m else 1


def get_quantity_from_tracker(tracker: Tracker) -> int:
    quantity_slot = tracker.get_slot("quantity")
    if quantity_slot:
        return normalize_quantity(quantity_slot)
    return extract_quantity_from_text(tracker.latest_message.get("text", ""))
def normalize_size(value: Any) -> str:
    text = str(value or "标准份").strip()
    # 优先级：标准相关 > 小 > 大，输入标准直接覆盖旧尺寸
    if any(k in text for k in ["标准", "中份", "正常", "普通", "常规"]):
        return "标准份"
    if "小" in text:
        return "小份"
    if "大" in text:
        return "大份"
    return "标准份"


def size_extra(size: Any) -> int:
    size = normalize_size(size)
    if size == "小份":
        return -2
    if size == "大份":
        return 4
    return 0


def normalize_category(value: Any) -> Optional[str]:
    if not value:
        return None
    text = str(value).strip()
    return CATEGORY_ALIASES.get(text, text if text in MENU else None)


def money(food: str, qty: int = 1, size: Any = "标准份") -> int:
    base_price = int(all_foods().get(food, {}).get("price", 0))
    unit_price = max(1, base_price + size_extra(size))
    return unit_price * normalize_quantity(qty)


def format_menu() -> str:
    lines = ["✨ 今日菜单分类如下："]
    for category, items in MENU.items():
        names = "、".join(f"{i['name']}¥{i['price']}" for i in items[:6])
        lines.append(f"• {category}：{names}")
    lines.append("\n大小份规则：小份 -2 元，标准份原价，大份 +4 元。")
    lines.append("你可以直接说：我要两份牛肉面 / 查看饮品 / 可乐多少钱。")
    return "\n".join(lines)


def format_cart(cart: List[Dict[str, Any]]) -> str:
    if not cart:
        return "当前购物车还是空的哦，先告诉我你想吃什么吧~"

    lines = ["🛒 当前购物车："]
    total = 0

    for idx, item in enumerate(cart, 1):
        qty = normalize_quantity(item.get("quantity"))
        food = item.get("food", "未知餐品")
        size = normalize_size(item.get("size"))
        subtotal = money(food, qty, size)
        total += subtotal

        unit_price = money(food, 1, size)
        lines.append(
            f"{idx}. {qty}份 {size} {food}｜单价 ¥{unit_price}｜小计 ¥{subtotal}"
        )

    lines.append(f"\n合计：¥{total}")
    lines.append("确认请说：确认下单；修改请说：去掉一份汉堡 / 把一个汉堡换成鸡翅 / 改成大份。")
    return "\n".join(lines)


def add_to_cart(cart: List[Dict[str, Any]], food: str, qty: int = 1, size: Any = "标准份") -> List[Dict[str, Any]]:
    qty = normalize_quantity(qty)
    size = normalize_size(size)

    for item in cart:
        if item.get("food") == food and normalize_size(item.get("size")) == size:
            item["quantity"] = normalize_quantity(item.get("quantity")) + qty
            item["size"] = size
            return cart

    cart.append({
        "food": food,
        "quantity": qty,
        "size": size,
    })
    return cart

def reset_item_size(cart: List[Dict[str, Any]], food: str) -> Tuple[List[Dict[str, Any]], bool]:
    """只把指定菜品size改为标准份，不删除菜品"""
    for item in cart:
        if item.get("food") == food:
            item["size"] = "标准份"
            return cart, True
    return cart, False

def remove_from_cart(cart: List[Dict[str, Any]], food: Optional[str], qty: int = 1) -> Tuple[List[Dict[str, Any]], bool]:
    if not cart:
        return cart, False

    qty = normalize_quantity(qty)

    if not food:
        cart.pop()
        return cart, True

    left = qty

    for idx in range(len(cart) - 1, -1, -1):
        item = cart[idx]
        if item.get("food") != food:
            continue

        item_qty = normalize_quantity(item.get("quantity"))

        if item_qty > left:
            item["quantity"] = item_qty - left
            return cart, True

        left -= item_qty
        cart.pop(idx)

        if left <= 0:
            return cart, True

    return cart, False


class ActionShowCategories(Action):
    def name(self) -> Text:
        return "action_show_categories"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        dispatcher.utter_message(text=format_menu())
        return []


class ActionShowCategoryItems(Action):
    def name(self) -> Text:
        return "action_show_category_items"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        category = normalize_category(tracker.get_slot("category"))

        if not category:
            dispatcher.utter_message(text="这个分类我没找到。可选：主食面食、中式盖饭、西式简餐、饮品、小吃。")
            return []

        items = MENU[category]
        text = f"🍽️ {category} 推荐：\n" + "\n".join(
            f"• {i['name']}｜¥{i['price']}｜{i['tag']}" for i in items
        ) + "\n\n想点哪个？比如：我要两份牛肉面。"

        dispatcher.utter_message(text=text)
        return [SlotSet("category", category)]


class ActionQueryPrice(Action):
    def name(self) -> Text:
        return "action_query_price"
    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        food = tracker.get_slot("food")
        item = all_foods().get(str(food))
        if not item:
            dispatcher.utter_message(text="我暂时没查到这个餐品价格。你可以说“查看菜单”看看可选餐品。")
            return [SlotSet("quantity", None), SlotSet("size", None)]
        dispatcher.utter_message(
            text=(
                f"💰 {food} 标准份单价 ¥{item['price']}。\n"
                f"小份 ¥{money(str(food), 1, '小份')}，"
                f"标准份 ¥{money(str(food), 1, '标准份')}，"
                f"大份 ¥{money(str(food), 1, '大份')}。"
            )
        )
        # 查询价格后清空槽
        return [SlotSet("quantity", None), SlotSet("size", None)]

class ActionAddToCart(Action):
    def name(self) -> Text:
        return "action_add_to_cart"
    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        food = tracker.get_slot("food")
        if not food or str(food) not in all_foods():
            dispatcher.utter_message(text="我还不知道你要点哪个餐品。可以说：我要两份牛肉面，或先说“查看菜单”。")
            return [SlotSet("quantity", None), SlotSet("size", None)]
        qty = get_quantity_from_tracker(tracker)
        size = normalize_size(tracker.get_slot("size"))
        cart = list(tracker.get_slot("cart") or [])
        cart = add_to_cart(cart, str(food), qty, size)
        dispatcher.utter_message(text=f"✅ 已加入购物车：{qty}份 {size} {food}。\n\n{format_cart(cart)}")
        # 新增：点餐完成清空数量、尺寸槽，下一次点餐不会继承旧值
        return [SlotSet("cart", cart), SlotSet("order_status", "has_items"), SlotSet("quantity", None), SlotSet("size", None)]


class ActionRemoveFromCart(Action):
    def name(self) -> Text:
        return "action_remove_from_cart"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        food = tracker.get_slot("food")
        qty = get_quantity_from_tracker(tracker)
        size = tracker.get_slot("size")
        cart = list(tracker.get_slot("cart") or [])
        if not cart:
            dispatcher.utter_message(response="utter_cart_empty")
            # 清空槽，防止残留
            return [SlotSet("quantity", None), SlotSet("size", None)]

        # 分支1：用户指令是去掉尺寸（去掉大份/去掉小份），仅恢复标准份，不删菜品
        if size and food:
            cart, ok = reset_item_size(cart, str(food))
            if ok:
                dispatcher.utter_message(text=f"已取消{food}的{size}规格，恢复标准份。\n\n{format_cart(cart)}")
                return [SlotSet("cart", cart), SlotSet("order_status", "has_items" if cart else "empty"),
                        SlotSet("quantity", None), SlotSet("size", None)]

        # 分支2：正常删除菜品原有逻辑（保留你原始代码）
        cart, ok = remove_from_cart(cart, str(food) if food else None, qty)
        if not ok:
            dispatcher.utter_message(text=f"购物车里没有找到 {food}。\n\n{format_cart(cart)}")
            return [SlotSet("cart", cart), SlotSet("quantity", None), SlotSet("size", None)]
        if food:
            dispatcher.utter_message(text=f"已去掉 {qty}份 {food}。\n\n{format_cart(cart)}")
        else:
            dispatcher.utter_message(text=f"已移除最后一项。\n\n{format_cart(cart)}")
        # 执行完清空quantity、size槽，解决跨菜品残留
        return [SlotSet("cart", cart), SlotSet("order_status", "has_items" if cart else "empty"),
                SlotSet("quantity", None), SlotSet("size", None)]

class ActionShowCart(Action):
    def name(self) -> Text:
        return "action_show_cart"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        dispatcher.utter_message(text=format_cart(list(tracker.get_slot("cart") or [])))
        return []


class ActionClearCart(Action):
    def name(self) -> Text:
        return "action_clear_cart"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        dispatcher.utter_message(text="购物车已清空。需要重新点餐可以说：查看菜单。")
        return [SlotSet("cart", []), SlotSet("order_status", "empty")]


class ActionModifyOrder(Action):
    def name(self) -> Text:
        return "action_modify_order"
    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        cart = list(tracker.get_slot("cart") or [])
        if not cart:
            dispatcher.utter_message(response="utter_cart_empty")
            return [SlotSet("quantity", None), SlotSet("size", None)]
        food = tracker.get_slot("food")
        qty = tracker.get_slot("quantity")
        size = tracker.get_slot("size")
        target_index = None
        # 精准匹配对应food条目，不再默认取最后一条
        if food:
            for idx, item in enumerate(cart):
                if item.get("food") == str(food):
                    target_index = idx
                    break
        if target_index is None:
            target_index = len(cart) - 1
        if food and str(food) in all_foods():
            cart[target_index]["food"] = str(food)
        if qty:
            cart[target_index]["quantity"] = normalize_quantity(qty)
        if size:
            cart[target_index]["size"] = normalize_size(size)
        dispatcher.utter_message(text=f"已修改订单。\n\n{format_cart(cart)}")
        # 修改完成清空槽，避免残留
        return [SlotSet("cart", cart), SlotSet("order_status", "has_items"), SlotSet("quantity", None), SlotSet("size", None)]



class ActionConfirmOrder(Action):
    def name(self) -> Text:
        return "action_confirm_order"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        cart = list(tracker.get_slot("cart") or [])

        if not cart:
            dispatcher.utter_message(response="utter_cart_empty")
            return []

        dispatcher.utter_message(text=f"🎉 订单已确认！\n\n{format_cart(cart)}\n\n后厨已经收到，我们会尽快准备。")
        return [SlotSet("order_status", "confirmed")]


class ActionDefaultFallback(Action):
    def name(self) -> Text:
        return "action_default_fallback"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: DomainDict) -> List[Any]:
        dispatcher.utter_message(
            text="抱歉，我没理解。你可以试试：查看菜单 / 我要两份牛肉面 / 把一个汉堡换成鸡翅 / 去掉一份汉堡 / 改成大份。"
        )
        return []


class ActionReplaceFood(Action):
    def name(self) -> Text:
        return "action_replace_food"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        cart = list(tracker.get_slot("cart") or [])
        user_text = tracker.latest_message.get("text", "")
        parse_result = parse_replace(user_text)

        if not parse_result:
            dispatcher.utter_message(text="没有识别到要替换的餐品，请说：把XX换成XX")
            return [SlotSet("quantity", None), SlotSet("size", None)]

        old_food, new_food, qty, size = parse_result
        reply_msg = replace_cart_food(cart, old_food, new_food, qty, size)
        dispatcher.utter_message(text=reply_msg)

        return [
            SlotSet("cart", cart),
            SlotSet("order_status", "has_items" if cart else "empty"),
            SlotSet("quantity", None),
            SlotSet("size", None)
        ]