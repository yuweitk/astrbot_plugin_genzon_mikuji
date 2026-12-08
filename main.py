"""东方幻存神签：图文 + 内联按钮版。

签文与图片全部来自本地数据（data/genzon.json + data/images/），
抽签、转运、查签均不调用 AI，也不依赖外部服务。
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from .image_hosting import (
    CosImageHosting,
    from_plugin_config,
    upload_with_fallback,
)

from .buttons import build_keyboard, is_own_button, send_with_buttons

PLUGIN_DIR = Path(__file__).parent
DATA_DIR = PLUGIN_DIR / "data"
IMAGE_DIR = DATA_DIR / "images"
BEIJING = timezone(timedelta(hours=8))

# 默认按钮
DEFAULT_BUTTONS = [
    {
        "__template_key": "button",
        "id": "again",
        "label": "再抽一签",
        "action": "command",
        "value": "/抽幻存神签",
        "style": "primary",
        "row": 0,
    },
    {
        "__template_key": "button",
        "id": "eight",
        "label": "八面骰",
        "action": "command",
        "value": "/抽幻存神签 八面",
        "style": "primary",
        "row": 0,
    },
    {
        "__template_key": "button",
        "id": "coins",
        "label": "抛硬币",
        "action": "command",
        "value": "/抽幻存神签 硬币",
        "style": "success",
        "row": 1,
    },
    {
        "__template_key": "button",
        "id": "lookup",
        "label": "查签",
        "action": "input",
        "value": "/查幻存神签 ",
        "style": "default",
        "row": 1,
    },
]

# 分项运势的显示顺序，常见项优先，其余按原顺序补在后面
FIELD_ORDER = [
    "运势", "健康", "学业", "工作", "事业", "交易", "财运",
    "恋爱", "姻缘", "人缘", "家庭", "住所", "移徙",
    "出行", "寻物", "失物", "争端", "疾病", "心愿",
]

# 吉凶等级按从高到低排序，用于显示
RANK_ORDER = ["大吉", "吉", "中吉", "小吉", "末吉", "平", "凶", "大凶", "最凶"]


def _load() -> list[dict[str, Any]]:
    """加载签库。"""
    path = DATA_DIR / "genzon.json"
    if not path.is_file():
        logger.error(f"[幻存神签] 签库缺失：{path}")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        logger.info(f"[幻存神签] 加载 {len(data)} 支签")
        return data
    except Exception as exc:
        logger.error(f"[幻存神签] 签库读取失败：{exc}")
        return []


def _field_sort_key(name: str) -> tuple[int, int]:
    """分项运势排序：常见项按预设顺序，其余按长度。"""
    if name in FIELD_ORDER:
        return (0, FIELD_ORDER.index(name))
    return (1, len(name))


@register(
    "genzon_mikuji",
    "yuweitk",
    "东方幻存神签：抽签、图文与内联按钮",
    "2.0.0",
    "https://github.com/yuweitk/astrbot_plugin_genzon_mikuji",
)
class GenzonMikujiPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        self._hosting = CosImageHosting(
            from_plugin_config(self.config), tag="mikuji"
        )
        self.slips = _load()

    # ---------- 抽签规则 ----------

    def _pick(self, method: str) -> tuple[dict[str, Any], str]:
        """按抽签方式选一签，返回 (签, 过程说明)。"""
        if not self.slips:
            raise RuntimeError("签库为空，请检查 data/genzon.json")

        if method == "八面":
            a, b, c = (random.randint(1, 8) for _ in range(3))
            number = (64 if a % 2 == 0 else 0) + (b - 1) * 8 + c
            if number > 128:
                return self._pick("八面")
            trace = f"八面骰　{a} · {b} · {c}"
            return self.slips[number - 1], trace

        if method == "硬币":
            faces = "".join(random.choice("正反") for _ in range(7))
            number = int(faces.replace("正", "0").replace("反", "1"), 2) + 1
            return self.slips[number - 1], f"七枚硬币　{' '.join(faces)}"

        # 默认六面骰：首掷 1-4，再掷两次，36A+6B+C-42
        while True:
            a = random.randint(1, 4)
            b, c = random.randint(1, 6), random.randint(1, 6)
            number = (a - 1) * 36 + (b - 1) * 6 + c
            if number <= 128:
                return self.slips[number - 1], f"六面骰　{a} · {b} · {c}"

    def _daily(self, platform: str, user_id: str) -> dict[str, Any]:
        """按日期和用户稳定生成今日签。"""
        if not self.slips:
            raise RuntimeError("签库为空")
        day = datetime.now(BEIJING).date().isoformat()
        key = json.dumps([day, platform, user_id], ensure_ascii=False).encode()
        number = hashlib.sha256(key).digest()[0] % len(self.slips) + 1
        return self.slips[number - 1]

    # ---------- 渲染 ----------

    def _render(self, slip: dict[str, Any], trace: str = "") -> str:
        """把签渲染成 markdown 正文（图片用占位符，稍后替换成 URL）。"""
        rank = slip.get("rank") or ""
        head = f"### 第{slip['number']:03d}签　{slip['character']} · {rank}"

        parts = [head]
        meta = []
        if slip.get("epithet"):
            meta.append(slip["epithet"])
        if slip.get("ability"):
            meta.append(slip["ability"])
        if meta:
            parts.append(f"> {'　·　'.join(meta)}")
        if trace:
            parts.append(f"> {trace}")

        parts.append("{{IMAGE}}")

        if slip.get("poem"):
            parts.append(f"**签诗**　{slip['poem']}")

        fields = slip.get("fields") or {}
        if fields:
            lines = []
            for name in sorted(fields, key=_field_sort_key):
                lines.append(f"- **{name}**：{fields[name]}")
            parts.append("**分项运势**\n" + "\n".join(lines))

        if slip.get("note"):
            parts.append(f"**签边小记**　{slip['note']}")

        if slip.get("comment"):
            parts.append(f"**解说**　{slip['comment']}")

        parts.append(f"原书第 {slip['page']} 页")

        return "\n\n".join(parts)

    def _image_path(self, slip: dict[str, Any]) -> Path | None:
        name = slip.get("image") or f"{slip['number']:03d}.png"
        path = IMAGE_DIR / name
        return path if path.is_file() else None

    def _with_image(self, text: str, url: str | None, slip: dict[str, Any]) -> str:
        """把图片占位符替换成 QQ markdown 图片语法。"""
        if not url:
            return text.replace("{{IMAGE}}\n\n", "").replace("{{IMAGE}}", "")
        width = int(self.config.get("image_width", 300))
        height = int(self.config.get("image_height", 426))
        alt = slip.get("character") or "签"
        img = f"![{alt} #{width}px #{height}px]({url})"
        return text.replace("{{IMAGE}}", img)

    # ---------- 查签 ----------

    def _lookup(self, query: str) -> dict[str, Any] | None:
        q = (query or "").strip()
        if not q:
            return None
        m = re.fullmatch(r"第?\s*(\d{1,3})\s*[签号]?", q)
        if m:
            n = int(m.group(1))
            if 1 <= n <= len(self.slips):
                return self.slips[n - 1]
            return None
        key = re.sub(r"[\s·・•.．()（）]", "", q)
        for s in self.slips:
            if key and key in re.sub(r"[\s·・•.．()（）]", "", s["character"]):
                return s
        return None

    # ---------- 发送 ----------

    async def _send_text(self, event: AstrMessageEvent, text: str) -> bool:
        """直接调 botpy 发 markdown + 键盘（与塔罗插件同一套逻辑）。"""
        try:
            uid = str(event.get_sender_id() or "")
            if uid and f"<@{uid}>" not in text:
                text = f"<@{uid}>\n{text}"
        except Exception:
            pass
        raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
        if raw is None:
            logger.warning("[幻存神签] 取不到 raw_message，回退纯文本")
            return False
        bot = getattr(event, "bot", None)
        api = getattr(bot, "api", None)
        if api is None:
            logger.warning("[幻存神签] 取不到 bot.api，回退纯文本")
            return False

        group_openid = getattr(raw, "group_openid", None)
        author = getattr(raw, "author", None)
        user_openid = getattr(raw, "user_openid", None) or getattr(
            author, "user_openid", None
        )

        payload: dict[str, Any] = {
            "markdown": {
                "content": text,
                "force_verify_image_resource": True,
            },
            "msg_type": 2,
            "msg_seq": random.randint(1, 10000),
        }

        message_id = str(
            getattr(getattr(event, "message_obj", None), "message_id", None)
            or getattr(raw, "id", None)
            or ""
        )
        if message_id:
            payload["msg_id"] = message_id
        else:
            event_id = str(getattr(raw, "event_id", None) or "")
            if event_id:
                payload["event_id"] = event_id

        keyboard = build_keyboard(
            self.config.get("buttons"),
            callback_prefix="genzon",
            fallback=DEFAULT_BUTTONS,
        )
        rows = keyboard.get("content", {}).get("rows") or []
        if rows:
            payload["keyboard"] = keyboard
        logger.info(f"[幻存神签] 发送 keyboard 行数={len(rows)} msg_id={'msg_id' in payload}")

        try:
            if group_openid:
                await self._post_with_fallback(
                    api.post_group_message, group_openid=group_openid, **payload
                )
            elif user_openid:
                await self._post_with_fallback(
                    api.post_c2c_message, openid=user_openid, **payload
                )
            else:
                logger.warning("[幻存神签] 无会话标识，回退纯文本")
                return False
        except Exception as exc:
            logger.error(f"[幻存神签] markdown 发送失败：{exc}")
            return False

        try:
            event._has_send_oper = True
        except Exception:
            pass
        return True

    async def _post_with_fallback(self, send_func: Any, **payload: Any) -> None:
        """event_id 失效时去掉被动回复字段重试。"""
        try:
            await send_func(**payload)
            return
        except Exception as exc:
            text = str(exc)
            retryable = (
                "40034027" in text
                or "不能回复消息" in text
                or "msg_id" in text
                or "事件不能回复" in text
            )
            if not retryable:
                raise
            logger.warning(f"[幻存神签] 被动回复被拒（{text[:80]}），改主动消息")

        retry = dict(payload)
        retry.pop("event_id", None)
        retry.pop("msg_id", None)
        retry["msg_seq"] = random.randint(1, 10000)
        await send_func(**retry)

    # ---------- 指令 ----------

    @filter.command("抽幻存神签", alias={"抽签", "抽神签"})
    async def draw(self, event: AstrMessageEvent, args: str = ""):
        """抽取一支幻存神签。"""
        event.stop_event()
        method = (args or "").strip()

        if method in ("帮助", "help"):
            yield event.plain_result(self._help_text())
            return

        if method not in ("", "六面", "八面", "硬币", "今日"):
            yield event.plain_result(
                "用法：/抽幻存神签 [六面|八面|硬币|今日]\n"
                "不带参数默认六面骰。"
            )
            return

        try:
            if method == "今日":
                slip = self._daily(event.get_platform_id(), event.get_sender_id())
                trace = f"今日签　{datetime.now(BEIJING).date().isoformat()}"
            else:
                slip, trace = self._pick(method)
        except Exception as exc:
            logger.error(f"[幻存神签] 抽签失败：{exc}")
            yield event.plain_result(f"⚠️ 抽签失败：{exc}")
            return

        text = self._render(slip, trace)
        url, image_id = None, ""
        path = self._image_path(slip)
        if path:
            try:
                url, image_id = await self._upload_image(event, path)
            except Exception as exc:
                logger.warning(f"[幻存神签] 图片上传失败，仅发文字：{exc}")
        text = self._with_image(text, url, slip)

        try:
            if not await self._send_text(event, text):
                yield event.plain_result(text)
        finally:
            # 必须等消息真正发出去再删素材，否则图片会裂。
            if image_id:
                await self._delete_image(event, image_id)

    @filter.command("查幻存神签")
    async def find(self, event: AstrMessageEvent, args: str = ""):
        """按签号或角色名查签。"""
        event.stop_event()
        slip = self._lookup(args)
        if not slip:
            yield event.plain_result(
                "没找到这支签。\n"
                "可以输入 001–128 的签号，或角色名（如 灵梦、露米娅）。"
            )
            return
        text = self._render(slip)
        url, image_id = None, ""
        path = self._image_path(slip)
        if path:
            try:
                url, image_id = await self._upload_image(event, path)
            except Exception:
                pass
        text = self._with_image(text, url, slip)
        try:
            if not await self._send_text(event, text):
                yield event.plain_result(text)
        finally:
            if image_id:
                await self._delete_image(event, image_id)

    @filter.command("幻存神签帮助")
    async def help_cmd(self, event: AstrMessageEvent):
        """查看用法。"""
        event.stop_event()
        yield event.plain_result(self._help_text())

    def _help_text(self) -> str:
        return (
            "东方幻存神签 · 128 支\n"
            "────────────────\n"
            "/抽幻存神签　随机抽一签（六面骰）\n"
            "/抽幻存神签 八面　八面骰\n"
            "/抽幻存神签 硬币　抛七枚硬币\n"
            "/抽幻存神签 今日　取今天的签\n"
            "/查幻存神签 灵梦　按角色或签号查\n"
            "────────────────\n"
            "签文与图片全部本地，不消耗 AI。"
        )

    # ---------- 图片上传 ----------

    async def _upload_image(
        self, event: AstrMessageEvent, path: Path
    ) -> tuple[str, str]:
        """QQ 临时素材优先；满额/失败时回退 COS 签名 URL（可在插件配置里关）"""
        data = path.read_bytes()
        suffix = path.suffix.lower() or ".jpg"

        async def _qq() -> tuple[str, str]:
            result = await self._upload_qq_image(event, path)
            if not result:
                raise RuntimeError("QQ 官方 Bot API 未就绪")
            return result

        return await upload_with_fallback(
            self._hosting, _qq, data, suffix, tag="mikuji"
        )

    async def _upload_qq_image(
        self, event: AstrMessageEvent, path: Path
    ) -> tuple[str, str] | None:
        """把本地图片上传为 QQ 临时素材，返回 (链接, image_id)。"""
        import hashlib as _hash
        import aiohttp
        from botpy.http import Route

        class MediaRoute(Route):
            DOMAIN = "api.bot.qq.com"

        bot = getattr(event, "bot", None)
        api = getattr(bot, "api", None)
        if api is None:
            return None

        data = path.read_bytes()
        if len(data) > 10 * 1024 * 1024:
            raise RuntimeError("图片超过 10MB")

        http = api._http
        md5 = _hash.md5(data).hexdigest()
        prepare = await http.request(
            MediaRoute("POST", "/v2/media-images/prepare"),
            json={
                "file_name": path.name,
                "file_size": len(data),
                "content_type": "image/png",
                "md5": md5,
                "sha1": _hash.sha1(data).hexdigest(),
            },
        )
        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.put(
                prepare["presigned_url"], data=data,
                headers={"Content-Type": "image/png"},
            ) as resp:
                if resp.status >= 300:
                    raise RuntimeError(f"上传失败 HTTP {resp.status}")
                etag = str(resp.headers.get("ETag") or "").strip('"') or md5
        done = await http.request(
            MediaRoute("POST", "/v2/media-images/complete"),
            json={"upload_id": prepare["upload_id"], "md5": etag},
        )
        return done.get("url"), str(done.get("image_id") or "")

    async def _delete_image(self, event: AstrMessageEvent, image_id: str) -> None:
        """删除临时素材，避免素材库攒满。"""
        from botpy.http import Route

        class MediaRoute(Route):
            DOMAIN = "api.bot.qq.com"

        bot = getattr(event, "bot", None)
        api = getattr(bot, "api", None)
        if api is None:
            return
        try:
            await api._http.request(
                MediaRoute("DELETE", "/v2/media-images/{image_id}/delete",
                           image_id=image_id)
            )
        except Exception as exc:
            logger.warning(f"[幻存神签] 素材 {image_id} 清理失败：{exc}")

    # ---------- 按钮回调 ----------

    @filter.button_action()
    async def on_button(self, event: AstrMessageEvent):
        """处理本插件按钮点击。"""
        interaction = event.get_button_interaction()
        if interaction is None:
            return
        if not is_own_button(interaction.action_id, "genzon"):
            return
        event.stop_event()
        data = interaction.data or {}
        value = str(data.get("c") or "").strip()
        if not value:
            return
        try:
            if value.startswith("/查幻存神签"):
                async for item in self.find(event, value[len("/查幻存神签"):].strip()):
                    yield item
            elif value.startswith("/抽幻存神签"):
                async for item in self.draw(event, value[len("/抽幻存神签"):].strip()):
                    yield item
            else:
                yield event.plain_result(f"未知动作：{value}")
        except Exception as exc:
            logger.error(f"[幻存神签] 按钮处理失败：{exc}")
            yield event.plain_result(f"执行失败：{exc}")

    async def terminate(self):
        logger.info("[幻存神签] 插件已卸载")
