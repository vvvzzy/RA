from __future__ import annotations
import os
import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

# 讯飞相关导入保留，仅作闲聊，不处理点餐
try:
    from sparkai.llm.llm import ChatSparkLLM
    from sparkai.core.messages import ChatMessage
    from xunfei import (
        SPARKAI_URL,
        SPARKAI_APP_ID,
        SPARKAI_API_SECRET,
        SPARKAI_API_KEY,
        SPARKAI_DOMAIN,
    )
    SPARK_AVAILABLE = True
    SPARK_IMPORT_ERROR = None
except Exception as exc:
    SPARK_AVAILABLE = False
    SPARK_IMPORT_ERROR = exc

load_dotenv()
app = Flask(__name__, template_folder="templates", static_folder="static")

# Rasa 接口地址不变
RASA_REST_URL = os.getenv(
    "RASA_REST_URL",
    "http://127.0.0.1:5005/webhooks/rest/webhook"
)
SPARK_CLIENT = None

# ===================== 全部删除本地点餐相关 =====================
# 1. 删除 USER_CARTS 本地购物车
# 2. 删除 actions 导入、MENU本地缓存
# 3. 删除 FOOD_ALIASES、find_food、add_to_cart、remove_from_cart、replace_cart_food、modify_size、parse_replace 所有工具函数
# 4. 删除 local_rasa_reply 本地点餐逻辑
# =================================================================

def join_rasa_messages(messages: list[dict]) -> str:
    """拼接Rasa多条返回消息，保持原输出格式"""
    parts = []
    for msg in messages:
        if msg.get("text"):
            parts.append(str(msg["text"]))
        if msg.get("buttons"):
            titles = [b["title"] for b in msg["buttons"] if b.get("title")]
            parts.append("可选操作：" + " / ".join(titles))
        if msg.get("image"):
            parts.append(f"[图片] {msg['image']}")
    return "\n".join(parts).strip()


def ask_rasa(message: str, sender_id: str) -> str:
    """请求Rasa，服务异常仅提示，不再执行任何本地点餐逻辑"""
    payload = {
        "sender": sender_id,
        "message": message
    }
    try:
        resp = requests.post(RASA_REST_URL, json=payload, timeout=8)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            reply = join_rasa_messages(data)
            if reply:
                return reply
    except Exception as exc:
        app.logger.warning("Rasa服务连接失败: %s", exc)
    # Rasa离线统一提示，无本地兜底点餐
    return "点餐服务暂时连接失败，请等待片刻后重试。你可以使用：查看菜单 / 我要一份牛肉面 / 把汉堡换成鸡翅 / 去掉一份可乐 / 改成大份 / 查看购物车 / 确认下单"


# 讯飞闲聊模块保留，禁止处理点餐
def get_spark_client():
    global SPARK_CLIENT
    if not SPARK_AVAILABLE:
        raise RuntimeError(f"讯飞导入失败：{SPARK_IMPORT_ERROR}")
    if SPARK_CLIENT is None:
        SPARK_CLIENT = ChatSparkLLM(
            spark_api_url=SPARKAI_URL,
            spark_app_id=SPARKAI_APP_ID,
            spark_api_key=SPARKAI_API_KEY,
            spark_api_secret=SPARKAI_API_SECRET,
            spark_llm_domain=SPARKAI_DOMAIN,
            streaming=False,
        )
    return SPARK_CLIENT


def ask_xunfei(message: str, sender_id: str) -> str:
    try:
        spark = get_spark_client()
        messages = [
            ChatMessage(
                role="system",
                content="你只是闲聊助手，不支持点餐、查价格、管理购物车、换餐、下单。用户提点餐需求，引导切换为rasa模式操作。"
            ),
            ChatMessage(role="user", content=message)
        ]
        result = spark.generate([messages])
        reply = result.generations[0][0].text.strip()
        return reply if reply else "讯飞未返回内容"
    except Exception as exc:
        app.logger.exception("讯飞调用异常：%s", exc)
        return f"讯飞调用失败：{exc}"


# 页面路由
@app.get("/")
def index():
    return render_template("index.html")


# 健康检测：移除本地menu状态，菜单完全由Rasa维护
@app.get("/health")
def health():
    return jsonify({
        "ok": True,
        "rasa_rest_url": RASA_REST_URL,
        "spark_available": SPARK_AVAILABLE,
        "spark_error": str(SPARK_IMPORT_ERROR) if SPARK_IMPORT_ERROR else None,
        "note": "全部点餐功能由Rasa+actions统一提供，已弃用本地点餐逻辑"
    })


# 聊天接口
@app.post("/chat")
def chat():
    body = request.get_json(silent=True) or {}
    msg = str(body.get("message") or "").strip()
    sender_id = str(body.get("senderId") or body.get("sender") or "web_user")
    chat_type = str(body.get("chatType") or body.get("engine") or "rasa").lower()

    if not msg:
        return jsonify({"ok": False, "reply": "请输入点餐内容"}), 400

    if chat_type == "rasa":
        reply = ask_rasa(msg, sender_id)
    elif chat_type == "xunfei":
        reply = ask_xunfei(msg, sender_id)
    else:
        reply = "引擎错误，仅支持 rasa(点餐) / xunfei(闲聊)"

    return jsonify({
        "ok": True,
        "engine": chat_type,
        "reply": reply
    })


if __name__ == "__main__":
    port = int(os.getenv("FLASK_PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=True)