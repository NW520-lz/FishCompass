"""Xianyu opportunity discovery radar, model heat board, business model breakdown, and explore planner."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from openai import OpenAI
from pydantic import BaseModel, Field

from app.api_errors import response_timestamp
from app.db import get_connection, json_loads_list, utc_now_iso
from app.services.ingestion_service import BROWSER_MARKET
from app.services.normalization import legacy_price_to_fen, normalize_term
from app.services.test_metrics_service import publication_item_ids

ModelCategory = Literal["llm", "video_generation", "image_generation", "coding_agent", "other"]
ModelStatus = Literal["connected", "monitored", "unmonitored"]
RiskLevel = Literal["low", "medium", "high"]
ExploreMode = Literal["all", "models", "business_models"]


class ExplorePlanRequest(BaseModel):
    mode: ExploreMode = "all"
    max_keywords: Annotated[int, Field(ge=1, le=20)] = 8
    exclude_recent_hours: Annotated[int, Field(ge=0, le=168)] = 6


class DiscoveryAiBriefRequest(BaseModel):
    days: Annotated[int, Field(ge=1, le=30)] = 7
    use_ai: bool = True


@dataclass(frozen=True, slots=True)
class CatalogModelSpec:
    model_key: str
    model_name: str
    category: ModelCategory
    aliases: tuple[str, ...]
    suggested_keywords: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BusinessModelSpec:
    key: str
    label: str
    description: str
    risk_level: RiskLevel
    risk_note: str
    service_name: str
    suggested_entry: str
    strong_terms: tuple[str, ...]
    medium_terms: tuple[str, ...]


# Built-in catalog of 28 mainstream & emerging AI models across 4 categories.
AI_MODEL_CATALOG: tuple[CatalogModelSpec, ...] = (
    # LLM (11)
    CatalogModelSpec(
        model_key="deepseek",
        model_name="DeepSeek",
        category="llm",
        aliases=("DeepSeek", "DeepSeek R1", "DeepSeek V3", "DeepSeekR1", "DeepSeekV3", "深度求索"),
        suggested_keywords=("DeepSeek API", "DeepSeek 教程", "DeepSeek 本地部署", "DeepSeek 满血"),
    ),
    CatalogModelSpec(
        model_key="claude",
        model_name="Claude",
        category="llm",
        aliases=("Claude", "Claude 3.5", "Claude 3.7", "Claude 4", "Claude Sonnet", "Claude Opus", "Anthropic"),
        suggested_keywords=("Claude API", "Claude 中转", "Claude 接入", "Claude 提示词"),
    ),
    CatalogModelSpec(
        model_key="claude_code",
        model_name="Claude Code",
        category="llm",
        aliases=("Claude Code", "ClaudeCode"),
        suggested_keywords=("Claude Code 接入", "Claude Code 配置", "Claude Code 教程", "Claude Code API"),
    ),
    CatalogModelSpec(
        model_key="chatgpt",
        model_name="ChatGPT / GPT",
        category="llm",
        aliases=("ChatGPT", "GPT", "GPT-4o", "GPT4o", "GPT-4", "GPT-5", "GPT5", "OpenAI", "OpenAI o3"),
        suggested_keywords=("ChatGPT API", "GPT API 中转", "GPT 提示词", "ChatGPT 教程"),
    ),
    CatalogModelSpec(
        model_key="codex",
        model_name="Codex",
        category="llm",
        aliases=("Codex", "OpenAI Codex", "Codex CLI"),
        suggested_keywords=("Codex 接入", "Codex 配置", "Codex API", "Codex 教程"),
    ),
    CatalogModelSpec(
        model_key="gemini",
        model_name="Gemini",
        category="llm",
        aliases=("Gemini", "Gemini Pro", "Gemini 2.5", "Gemini2.5", "Gemini Flash"),
        suggested_keywords=("Gemini API", "Gemini 接入", "Gemini 教程"),
    ),
    CatalogModelSpec(
        model_key="qwen",
        model_name="Qwen / 千问",
        category="llm",
        aliases=("Qwen", "Qwen3", "Qwen2.5", "千问", "通义千问"),
        suggested_keywords=("Qwen API", "通义千问 部署", "千问 提示词"),
    ),
    CatalogModelSpec(
        model_key="kimi",
        model_name="Kimi",
        category="llm",
        aliases=("Kimi", "Moonshot", "月之暗面"),
        suggested_keywords=("Kimi API", "Kimi 教程", "Kimi 提示词"),
    ),
    CatalogModelSpec(
        model_key="doubao",
        model_name="豆包",
        category="llm",
        aliases=("豆包", "Doubao", "火山方舟"),
        suggested_keywords=("豆包 API", "豆包 教程", "豆包 工作流"),
    ),
    CatalogModelSpec(
        model_key="grok",
        model_name="Grok",
        category="llm",
        aliases=("Grok", "Grok 3", "Grok3", "xAI"),
        suggested_keywords=("Grok API", "Grok 接入", "Grok 教程"),
    ),
    CatalogModelSpec(
        model_key="llama",
        model_name="Llama",
        category="llm",
        aliases=("Llama", "Llama 3", "Llama3", "Llama 4", "Llama4"),
        suggested_keywords=("Llama 本地部署", "Llama 微调", "Llama API"),
    ),
    # Video Generation (8)
    CatalogModelSpec(
        model_key="seedance",
        model_name="Seedance / 即梦",
        category="video_generation",
        aliases=("Seedance", "即梦", "即梦AI", "Jimeng"),
        suggested_keywords=("Seedance 视频生成", "即梦 视频代生成", "Seedance API", "即梦 教程"),
    ),
    CatalogModelSpec(
        model_key="kling",
        model_name="可灵 / Kling",
        category="video_generation",
        aliases=("可灵", "Kling", "可灵AI", "KlingAI"),
        suggested_keywords=("可灵 视频生成", "可灵 代生成", "Kling API", "可灵 教程"),
    ),
    CatalogModelSpec(
        model_key="veo",
        model_name="Veo",
        category="video_generation",
        aliases=("Veo", "Veo2", "Veo3", "Veo 2", "Veo 3"),
        suggested_keywords=("Veo3", "Veo 视频生成", "Veo API", "Veo 代生成"),
    ),
    CatalogModelSpec(
        model_key="sora",
        model_name="Sora",
        category="video_generation",
        aliases=("Sora", "Sora2", "Sora 2"),
        suggested_keywords=("Sora 视频", "Sora 代生成", "Sora 提示词"),
    ),
    CatalogModelSpec(
        model_key="hailuo",
        model_name="海螺 / Hailuo",
        category="video_generation",
        aliases=("海螺", "Hailuo", "海螺AI", "MiniMax"),
        suggested_keywords=("海螺 AI 视频", "海螺 视频代生成", "Hailuo API"),
    ),
    CatalogModelSpec(
        model_key="runway",
        model_name="Runway",
        category="video_generation",
        aliases=("Runway", "RunwayML", "Gen-3", "Gen-4"),
        suggested_keywords=("Runway 视频生成", "Runway 代跑", "Runway 教程"),
    ),
    CatalogModelSpec(
        model_key="vidu",
        model_name="Vidu",
        category="video_generation",
        aliases=("Vidu", "Vidu AI", "ViduAI"),
        suggested_keywords=("Vidu 视频生成", "Vidu 代生成", "Vidu API"),
    ),
    CatalogModelSpec(
        model_key="wan",
        model_name="Wan / 通义万相",
        category="video_generation",
        aliases=("通义万相", "万相", "Wan", "Wan2.1", "Wan 2.1", "Wan2.2", "WanX"),
        suggested_keywords=("通义万相 视频", "Wan2.1 部署", "万相 ComfyUI"),
    ),
    # Image Generation (3)
    CatalogModelSpec(
        model_key="midjourney",
        model_name="Midjourney",
        category="image_generation",
        aliases=("Midjourney", "MJ出图", "MJ画图", "MJ提示词", "MJ代画", "MJ教程"),
        suggested_keywords=("Midjourney 提示词", "Midjourney 代出图", "Midjourney 教程"),
    ),
    CatalogModelSpec(
        model_key="flux",
        model_name="Flux",
        category="image_generation",
        aliases=("Flux", "Flux.1", "Flux Kontext"),
        suggested_keywords=("Flux 出图", "Flux 工作流", "Flux ComfyUI"),
    ),
    CatalogModelSpec(
        model_key="nano_banana",
        model_name="Nano Banana / 生图",
        category="image_generation",
        aliases=("Nano Banana", "NanoBanana", "香蕉生图", "AI生图", "AI绘画"),
        suggested_keywords=("Nano Banana 生图", "Nano Banana API", "AI 生图 提示词"),
    ),
    # Coding & Agent (6)
    CatalogModelSpec(
        model_key="cursor",
        model_name="Cursor",
        category="coding_agent",
        aliases=("Cursor", "Cursor IDE"),
        suggested_keywords=("Cursor 配置", "Cursor 教程", "Cursor 提示词"),
    ),
    CatalogModelSpec(
        model_key="windsurf",
        model_name="Windsurf",
        category="coding_agent",
        aliases=("Windsurf",),
        suggested_keywords=("Windsurf 配置", "Windsurf 教程"),
    ),
    CatalogModelSpec(
        model_key="coze",
        model_name="Coze / 扣子",
        category="coding_agent",
        aliases=("Coze", "扣子", "扣子工作流"),
        suggested_keywords=("Coze 工作流", "扣子 智能体 模板", "扣子 教程"),
    ),
    CatalogModelSpec(
        model_key="dify",
        model_name="Dify",
        category="coding_agent",
        aliases=("Dify", "Dify工作流"),
        suggested_keywords=("Dify 部署", "Dify 工作流 模板", "Dify 搭建"),
    ),
    CatalogModelSpec(
        model_key="comfyui",
        model_name="ComfyUI",
        category="coding_agent",
        aliases=("ComfyUI", "Comfy UI"),
        suggested_keywords=("ComfyUI 部署", "ComfyUI 工作流", "ComfyUI 整合包"),
    ),
    CatalogModelSpec(
        model_key="openclaw",
        model_name="OpenClaw / MCP",
        category="coding_agent",
        aliases=("OpenClaw", "MCP", "MCP Server", "Agent工作流"),
        suggested_keywords=("OpenClaw 部署", "MCP 配置 教程", "AI Agent 搭建"),
    ),
)

BUSINESS_MODEL_SPECS: tuple[BusinessModelSpec, ...] = (
    BusinessModelSpec(
        key="model_api_quota",
        label="模型额度 / API / 兑换码",
        description="按量/按次提供大模型或视频模型 API 接入、调用额度、官转接口或合规兑换码",
        risk_level="low",
        risk_note="需确认上游转售与商业调用权限，清晰说明计费单位与售后范围，避免承诺「无限额度」。",
        service_name="模型 API 额度与按量接入服务",
        suggested_entry="主攻高需求模型的稳定直连/官转按量套餐，明码标价与交付核验流程。",
        strong_terms=(
            "api", "中转", "官转", "接口", "额度", "token", "兑换码", "激活码", "秘钥", "密钥",
            "apikey", "api key", "按量", "调用", "直连", "通道", "口子", "积分", "点数", "算力",
            "卡密", "满血版", "充值卡",
        ),
        medium_terms=("接入", "并发", "不排队", "按次"),
    ),
    BusinessModelSpec(
        key="custom_generation",
        label="代跑 / 代生成 / 定制出片出图",
        description="按单/按条帮买家代生成 AI 视频、AI 绘图、漫剧分镜或电商素材，低门槛高客单",
        risk_level="low",
        risk_note="建议明确交付画质、时长、修改次数与合规素材边界，不接侵权或敏感内容定制。",
        service_name="AI 视频/绘图按单代跑与定制出片",
        suggested_entry="依托已接入的视频/生图模型，推出「电商素材/短视频分镜/漫剧代出片」按条或套餐计费，主打省心直出。",
        strong_terms=(
            "代生成", "代跑", "代做", "代出片", "代出图", "代画", "代剪", "代制作", "定制视频",
            "定制出片", "定制图", "帮生成", "帮你生成", "帮做", "按条", "单条", "漫剧制作",
            "视频定制", "定制", "ai修图", "ai换脸", "代写",
        ),
        medium_terms=("出片", "出图", "图生视频", "文生视频", "直出", "漫剧"),
    ),
    BusinessModelSpec(
        key="course_tutorial",
        label="卖课 / 教程 / 陪跑训练营",
        description="售卖 AI 工具实操教程、系统视频课、变现陪跑或 1v1 上手指导服务",
        risk_level="low",
        risk_note="仅售卖原创或获合法授权的课程内容，禁止夸大变现承诺与搬运盗版网课。",
        service_name="AI 工具实操教程与 1v1 上手指导",
        suggested_entry="针对热度飙升的新模型（如可灵/即梦/Claude Code）推出 30 分钟上手指南或 1v1 实操演示课，沉淀复购。",
        strong_terms=(
            "教程", "视频课", "课程", "训练营", "陪跑", "教学", "实操课", "入门课", "大师课",
            "网课", "保姆级", "手把手", "1对1", "1v1", "一对一", "学习班", "从零到一", "从0到1",
            "实战课", "变现课", "教学课",
        ),
        medium_terms=("攻略", "指南", "学习", "入门"),
    ),
    BusinessModelSpec(
        key="materials_prompts",
        label="卖资料 / 提示词 / 工作流模板",
        description="售卖提示词库、Prompt 合集、资料包、Coze/Dify/ComfyUI 现成工作流模板",
        risk_level="low",
        risk_note="以自研整理的结构化提示词与可复用工作流模板为主，规避侵权搬运与站外引流。",
        service_name="场景化提示词库与工作流模板资料",
        suggested_entry="将高频模型玩法整理为「行业提示词手册 + ComfyUI/Coze/Dify 现成模板包」，低边际成本交付并反哺定制引流。",
        strong_terms=(
            "提示词", "prompt", "咒语", "资料", "资料包", "电子书", "工作流模板", "模板",
            "素材包", "词库", "指令集", "知识库", "干货", "手册", "合集", "sop", "rules",
        ),
        medium_terms=("pdf", "合辑", "文档", "精选", "全套"),
    ),
    BusinessModelSpec(
        key="deployment_workflow",
        label="工具部署 / 环境配置 / Agent 搭建",
        description="远程部署 ComfyUI/DeepSeek/OpenClaw/Dify/Cursor 环境配置、插件安装与 Agent 搭建",
        risk_level="low",
        risk_note="技术服务溢价高，需明确远程支持范围、系统环境要求与交付验收标准。",
        service_name="AI 工具远程部署与 Agent 环境配置",
        suggested_entry="面向开发者与效率用户提供 ComfyUI / Dify / Claude Code / OpenClaw 远程安装、MCP 接入与工作流搭建服务。",
        strong_terms=(
            "部署", "本地部署", "私有化部署", "环境配置", "配置服务", "远程安装", "安装调试",
            "一键整合包", "整合包", "搭建", "agent搭建", "智能体搭建", "mcp配置", "远程协助",
            "调试", "接入配置", "服务器部署", "docker部署", "源码部署", "工作流搭建", "远程部署",
        ),
        medium_terms=("配置", "安装", "环境", "本地运行", "插件"),
    ),
    BusinessModelSpec(
        key="account_sharing",
        label="成品账号 / 会员拼车（高风险预警）",
        description="售卖成品号、共享号、拼车合租、代充会员等高封号与合规风险模式",
        risk_level="high",
        risk_note="高风险预警：成品账号倒卖、会员拼车合租、代充及网络代理容易触发闲鱼下架与封号纠纷，严禁作为拓展业务。",
        service_name="成品账号与会员拼车（严禁拓展）",
        suggested_entry="高风险违规模式，禁止拓展。",
        strong_terms=(
            "成品号", "成品账号", "账号", "租号", "共享号", "拼车", "合租", "代充", "会员充值",
            "独享号", "独享账号", "plus账号", "pro账号", "代购会员", "充会员", "家庭组", "车位",
            "满血号", "现货号", "卖号", "买号",
        ),
        medium_terms=(),
    ),
)

BUSINESS_MODEL_BY_KEY: dict[str, BusinessModelSpec] = {spec.key: spec for spec in BUSINESS_MODEL_SPECS}
EXPANSION_SERVICE_KEYS: tuple[str, ...] = (
    "custom_generation",
    "materials_prompts",
    "course_tutorial",
    "deployment_workflow",
)

NEGATED_ACCOUNT_RE = re.compile(
    r"(?:无需|不用|免|不要|无须|不需要|不需)(?:登录|海外|官方|买|购买)?账号"
)

# Business model search seeds for auto-exploration (strictly compliant; zero account_sharing).
BUSINESS_MODEL_SEEDS: tuple[tuple[str, str], ...] = (
    ("AI 教程", "探测 AI 卖课/实操教程需求与客单价带"),
    ("AI 提示词 资料", "探测 Prompt 提示词与资料包低成本变现需求"),
    ("AI 视频代生成", "探测 AI 视频按条代跑/定制出片需求"),
    ("AI 工作流 模板", "探测 Coze/Dify/ComfyUI 现成工作流模板需求"),
    ("ComfyUI 部署", "探测 ComfyUI 本地部署与整合包技术服务需求"),
    ("DeepSeek 教程", "探测 DeepSeek 实操课程与本地部署需求"),
    ("Coze 扣子 工作流", "探测扣子智能体工作流模板与定制需求"),
    ("Dify 部署 搭建", "探测 Dify 企业/个人知识库搭建服务需求"),
    ("Midjourney 提示词", "探测 AI 绘图提示词与代出图需求"),
    ("AI 漫剧 代制作", "探测漫剧分镜/短视频代制作高客单需求"),
    ("AI Agent 搭建", "探测 Agent 与 MCP 工具链搭建服务需求"),
    ("Claude Code 配置", "探测 Claude Code 环境配置与接入服务需求"),
)

# Priority model search seeds for auto-exploration.
PRIORITY_MODEL_SEEDS: tuple[tuple[str, str], ...] = (
    ("可灵 视频生成", "主流 AI 视频模型，探查可灵需求与竞争度"),
    ("Sora 视频", "高热度 AI 视频模型，探查 Sora 相关变现机会"),
    ("Veo3", "新兴谷歌视频模型，探查早期低竞争红利"),
    ("Seedance 视频生成", "即梦/Seedance 视频赛道核心词巡航"),
    ("Claude Code 接入", "高客单 AI 编程 Agent 新趋势词"),
    ("Cursor 配置", "AI 编程高频需求词，覆盖配置与教程"),
    ("DeepSeek API", "头部国产大模型 API 与部署需求基线"),
    ("海螺 AI 视频", "国产视频模型，探查细分代跑与额度需求"),
    ("Runway 视频", "海外成熟视频模型，探查代跑与教程价格带"),
    ("Codex 接入", "OpenAI Codex 新兴编程 Agent 机会探查"),
    ("Gemini API", "谷歌多模态大模型接入与提示词需求"),
    ("Flux 出图", "开源高质量生图模型，探查工作流与代出图"),
    ("Nano Banana 生图", "新兴热门生图模型，探查早期需求"),
    ("通义万相 视频", "开源视频模型，探查本地部署与整合包需求"),
    ("Vidu 视频", "国产视频生成模型细分需求探查"),
    ("Grok API", "xAI 新模型需求与客单价探查"),
    ("Windsurf 配置", "AI IDE 细分竞品配置与教程机会"),
    ("OpenClaw 部署", "新兴 Agent/MCP 部署服务蓝海词"),
)

# Sensitive / risky / spam terms filtered out from snowball mining and AI recommendations.
SNOWBALL_BLACKLIST: tuple[str, ...] = (
    "代充", "充值", "账号", "租号", "共享号", "成品号", "独享号", "拼车", "合租", "车位",
    "破解", "翻墙", "梯子", "免翻", "外网", "科学上网", "魔法", "节点", "vpn",
    "微信", "vx", "加v", "私聊", "拍下", "秒发", "包售后", "白嫖", "无限", "免费",
    "永久", "套路", "渠道", "售出不退", "无二次", "发货", "福利", "包邮", "自用",
    "全新", "闲鱼", "咸鱼", "现货", "正品", "自动发", "拍前", "低价", "白菜",
)

SNOWBALL_GENERIC_TERMS: frozenset[str] = frozenset({
    "合集", "全套", "使用", "支持", "提供", "闲鱼", "全新", "链接", "咨询", "体验",
    "功能", "服务", "说明", "产品", "信息", "方法", "操作", "基础", "简单", "完整",
    "普通人", "快速", "可以", "都能", "随时", "可用", "高效", "稳定", "官方", "最新",
    "在线", "自动", "人工", "包含", "内容", "详细", "适合", "需要", "直接", "一键",
    "自己", "一个", "一款", "专业", "优质", "高清", "超清", "热门", "推荐", "原创",
    "教程", "资料", "课程", "模板", "配置", "部署", "搭建", "安装", "调试", "定制",
    "代做", "攻略", "指南", "手册", "干货", "文档", "素材", "视频", "图片", "工具",
    "软件", "插件", "环境", "本地", "远程", "教学", "学习", "入门", "实战", "制作",
    "生成", "样本", "测试",
    "ai", "aigc", "pro", "plus", "max", "vip", "svip", "app", "web", "pc",
})

_AI_SCOPED_SNOWBALL_MARKERS: tuple[str, ...] = (
    "ai", "api", "mcp", "gpt", "prompt", "提示词", "智能体", "工作流",
    "漫剧", "分镜", "生图", "生视频", "代生成", "大模型", "模型",
)

# High-value AI domain phrases prioritized in snowball mining.
HIGH_SIGNAL_DOMAIN_PHRASES: tuple[str, ...] = (
    "漫剧分镜", "AI视频生成", "视频代生成", "图生视频", "文生视频", "短视频", "电商素材",
    "提示词", "工作流模板", "工作流", "本地部署", "环境配置", "远程部署", "整合包",
    "陪跑训练营", "实战教程", "保姆级", "定制出片", "按条计费", "按量计费", "API接口",
    "官转", "满血版", "智能体", "知识库", "分镜", "出片", "出图", "代跑", "代生成",
)

_ALNUM_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[\s.-]?\d+(?:\.\d+)?)?")
_CN_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_ZH_MIXED_DIGIT_RE = re.compile(r"[\u4e00-\u9fff]\d|\d[\u4e00-\u9fff]")
_HASHTAG_RE = re.compile(r"[#＃]([\w\u4e00-\u9fff.\-]{2,18})")
_BRACKET_TAG_RE = re.compile(r"\[[^\]]{1,12}\]")


def percentile_fen(sorted_fen: list[int], p: float) -> int | None:
    """Index-based percentile in fen (from open-source-study.md); returns None for empty list."""
    if not sorted_fen:
        return None
    idx = int(p * (len(sorted_fen) - 1) + 0.5)
    idx = max(0, min(len(sorted_fen) - 1, idx))
    return sorted_fen[idx]


def _parse_utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp.astimezone(UTC)


def _row_price_fen(row: dict) -> int | None:
    if row.get("price_fen") is not None:
        return int(row["price_fen"])
    if row.get("price") is not None:
        return legacy_price_to_fen(float(row["price"]))
    return None


def _want_change(latest: dict, history: list[dict], now: datetime) -> int | None:
    """Compute positive 24h want delta reusing browser_market_service monotonicity rules."""
    measured_at = _parse_utc(latest["observed_at"])
    if measured_at < now - timedelta(hours=24):
        return None
    baseline = None
    ceiling = latest["want_count"]
    for row in history:
        age = measured_at - _parse_utc(row["observed_at"])
        if age < timedelta(0):
            continue
        if age > timedelta(hours=24):
            break
        value = row["want_count"]
        if value is None:
            continue
        if value > ceiling:
            return None
        ceiling = value
        if age >= timedelta(hours=1):
            baseline = value
    return None if baseline is None else latest["want_count"] - baseline


def _compute_item_want_delta(observations: list[dict], now: datetime) -> int | None:
    """Prefer BROWSER_MARKET history for 24h want delta; fall back to full non-demo history."""
    bm_obs = [row for row in observations if row["trigger_type"] == BROWSER_MARKET]
    bm_with_wants = [row for row in bm_obs if row["want_count"] is not None]
    if len(bm_with_wants) >= 2:
        newest_bm_ts = _parse_utc(bm_with_wants[0]["observed_at"])
        has_bm_baseline_span = any(
            timedelta(hours=1) <= (newest_bm_ts - _parse_utc(r["observed_at"])) <= timedelta(hours=24)
            for r in bm_with_wants[1:]
        )
        if has_bm_baseline_span:
            return _want_change(bm_with_wants[0], bm_obs, now)
    any_wants = next((row for row in observations if row["want_count"] is not None), None)
    if any_wants is None:
        return None
    return _want_change(any_wants, observations, now)


def _normalize_db_category(raw: str) -> ModelCategory:
    cleaned = (raw or "").strip().lower()
    if cleaned in {"video", "video_generation"}:
        return "video_generation"
    if cleaned in {"llm", "image_generation", "coding_agent", "other"}:
        return cleaned  # type: ignore[return-value]
    return "other"


@dataclass(slots=True)
class _DetectorModel:
    model_key: str
    model_name: str
    category: ModelCategory
    status: ModelStatus
    monitored_model_id: str | None
    aliases: list[str]
    suggested_keywords: list[str]


def _build_model_registry(conn: sqlite3.Connection) -> list[_DetectorModel]:
    """Merge DB monitored_models with the built-in 28-model AI catalog without duplicate ghosts."""
    db_rows = conn.execute("SELECT * FROM monitored_models ORDER BY id ASC").fetchall()

    catalog_by_term: dict[str, CatalogModelSpec] = {}
    for spec in AI_MODEL_CATALOG:
        for term in (spec.model_name, *spec.aliases):
            norm = normalize_term(term)
            if norm:
                catalog_by_term.setdefault(norm, spec)

    matched_catalog_keys: set[str] = set()
    registry: list[_DetectorModel] = []

    for row in db_rows:
        db_name = str(row["name"]).strip()
        db_aliases = [a.strip() for a in json_loads_list(row["aliases_json"]) if a.strip()]
        db_keywords = [k.strip() for k in json_loads_list(row["keywords_json"]) if k.strip()]
        db_terms = {normalize_term(t) for t in (db_name, *db_aliases) if normalize_term(t)}

        linked_spec: CatalogModelSpec | None = None
        for term in db_terms:
            spec = catalog_by_term.get(term)
            if spec is not None and spec.model_key not in matched_catalog_keys:
                linked_spec = spec
                matched_catalog_keys.add(spec.model_key)
                break

        merged_aliases = list(dict.fromkeys([
            db_name,
            *db_aliases,
            *(linked_spec.aliases if linked_spec else ()),
        ]))
        merged_keywords = list(dict.fromkeys([
            *db_keywords,
            *(linked_spec.suggested_keywords if linked_spec else ()),
            db_name,
        ]))
        status: ModelStatus = "connected" if bool(row["is_integrated"]) else "monitored"
        registry.append(
            _DetectorModel(
                model_key=linked_spec.model_key if linked_spec else f"model_{row['id']}",
                model_name=db_name,
                category=_normalize_db_category(str(row["category"])),
                status=status,
                monitored_model_id=str(row["id"]),
                aliases=merged_aliases,
                suggested_keywords=merged_keywords,
            )
        )

    for spec in AI_MODEL_CATALOG:
        if spec.model_key in matched_catalog_keys:
            continue
        registry.append(
            _DetectorModel(
                model_key=spec.model_key,
                model_name=spec.model_name,
                category=spec.category,
                status="unmonitored",
                monitored_model_id=None,
                aliases=list(spec.aliases),
                suggested_keywords=list(spec.suggested_keywords),
            )
        )

    return registry


def _compile_term_pattern(term: str) -> re.Pattern[str] | None:
    norm = normalize_term(term)
    if not norm:
        return None
    compact = norm.replace(" ", "")
    if compact.isascii():
        body = r"[\s._-]*".join(re.escape(part) for part in norm.split())
        end = r"(?![a-z0-9]|\.[0-9])" if compact[-1].isdigit() else r"(?![a-z])"
        return re.compile(rf"(?<![a-z0-9]){body}{end}")
    return re.compile(re.escape(norm))


def _compile_model_detector(registry: list[_DetectorModel]):
    """Compile longest-span non-overlapping model detector (e.g. Claude Code beats bare Claude)."""
    rules: list[tuple[str, str, re.Pattern[str]]] = []
    for entry in registry:
        seen_norms: set[str] = set()
        for raw_alias in (entry.model_name, *entry.aliases):
            # Split slash display names like "Seedance / 即梦" only if exact alias isn't already present
            parts = [raw_alias] if "/" not in raw_alias else [p.strip() for p in raw_alias.split("/") if p.strip()]
            for part in parts:
                norm = normalize_term(part)
                if not norm or norm in seen_norms:
                    continue
                seen_norms.add(norm)
                pattern = _compile_term_pattern(part)
                if pattern is not None:
                    rules.append((entry.model_key, norm, pattern))

    def detect(text: str) -> list[str]:
        norm_text = normalize_term(text)
        if not norm_text:
            return []
        hits: list[tuple[int, int, str]] = []
        for model_key, _norm, pattern in rules:
            for match in pattern.finditer(norm_text):
                hits.append((match.start(), match.end(), model_key))
        occupied: list[tuple[int, int]] = []
        found: list[str] = []
        seen_keys: set[str] = set()
        for start, end, model_key in sorted(hits, key=lambda h: (-(h[1] - h[0]), h[0], h[2])):
            if any(start < occ_end and end > occ_start for occ_start, occ_end in occupied):
                continue
            occupied.append((start, end))
            if model_key not in seen_keys:
                seen_keys.add(model_key)
                found.append(model_key)
        return found

    return detect


def _term_hits(norm_text: str, term: str) -> bool:
    if not norm_text:
        return False
    term_norm = normalize_term(term)
    if not term_norm:
        return False
    if term_norm.replace(" ", "").isascii():
        body = r"\s*".join(re.escape(part) for part in term_norm.split())
        return bool(re.search(rf"(?<![a-z0-9]){body}(?![a-z0-9])", norm_text))
    return term_norm in norm_text


def classify_business_model(title: str, description: str = "", scope: str = "") -> str:
    """Classify a Xianyu AI listing into 1 primary business model among the 6 buckets."""
    title_clean = NEGATED_ACCOUNT_RE.sub(" ", normalize_term(title))
    desc_clean = NEGATED_ACCOUNT_RE.sub(" ", normalize_term(description))
    scope_clean = normalize_term(scope.removeprefix("browser-search:").removeprefix("browser-seller:"))

    # 1. Compliance-first check: flag account sharing / member pooling immediately.
    account_spec = BUSINESS_MODEL_BY_KEY["account_sharing"]
    if any(_term_hits(title_clean, term) for term in account_spec.strong_terms):
        return "account_sharing"
    if desc_clean and any(_term_hits(desc_clean, term) for term in ("成品号", "成品账号", "租号", "共享号", "拼车", "合租", "代充", "独享号")):
        return "account_sharing"

    # 2. Score the 5 compliant monetization buckets.
    scores: dict[str, float] = {}
    for spec in BUSINESS_MODEL_SPECS:
        if spec.key == "account_sharing":
            continue
        score = 0.0
        for term in spec.strong_terms:
            if _term_hits(title_clean, term):
                score += 3.0
            elif desc_clean and _term_hits(desc_clean, term):
                score += 1.2
            elif scope_clean and _term_hits(scope_clean, term):
                score += 0.6
        for term in spec.medium_terms:
            if _term_hits(title_clean, term):
                score += 1.2
            elif desc_clean and _term_hits(desc_clean, term):
                score += 0.5
        scores[spec.key] = score

    best_key = max(scores, key=lambda k: (scores[k], k == "model_api_quota"))
    if scores[best_key] > 0:
        return best_key

    # 3. Clean fallback when title only mentions generic generation terms.
    if any(tok in title_clean for tok in ("视频", "出片", "出图", "绘画", "生图", "漫剧")):
        return "custom_generation"
    return "model_api_quota"


def _is_blacklisted_term(term: str) -> bool:
    low = normalize_term(term)
    if not low or low in SNOWBALL_GENERIC_TERMS:
        return True
    if low.isdigit():
        return True
    if _ZH_MIXED_DIGIT_RE.search(low):
        return True
    return any(bad in low for bad in SNOWBALL_BLACKLIST)


def _strip_generic_edges(term: str) -> str:
    cleaned = term.strip()
    for generic in ("全套", "合集", "最新", "官方", "高清", "一键", "快速", "支持", "提供"):
        if cleaned.startswith(generic) and len(cleaned) > len(generic) + 1:
            cleaned = cleaned[len(generic):]
        if cleaned.endswith(generic) and len(cleaned) > len(generic) + 1:
            cleaned = cleaned[:-len(generic)]
    return cleaned.strip()


def _extract_snowball_terms(title: str) -> set[str]:
    cleaned = _BRACKET_TAG_RE.sub(" ", title or "")
    terms: set[str] = set()

    # 1. Domain phrases (full meaningful compounds)
    low = cleaned.lower()
    for phrase in HIGH_SIGNAL_DOMAIN_PHRASES:
        if phrase.lower() in low and not _is_blacklisted_term(phrase):
            terms.add(phrase)

    # 2. Hashtags
    for match in _HASHTAG_RE.findall(cleaned):
        tok = match.strip(" .-")
        if len(tok) >= 2 and not _is_blacklisted_term(tok):
            terms.add(tok)

    # 3. Alphanumeric model/tool tokens (e.g. Veo3, GPT-4o, ComfyUI)
    for match in _ALNUM_TOKEN_RE.findall(cleaned):
        tok = re.sub(r"\s+", " ", match).strip(" .-")
        if len(tok) >= 2 and not _is_blacklisted_term(tok):
            terms.add(tok)

    # 4. 2~4 char Chinese n-grams (per open-source-study.md §4)
    for run in _CN_RUN_RE.findall(cleaned):
        max_n = min(4, len(run))
        for n in range(2, max_n + 1):
            for idx in range(0, len(run) - n + 1):
                gram = _strip_generic_edges(run[idx : idx + n])
                if len(gram) < 2 or _is_blacklisted_term(gram):
                    continue
                terms.add(gram)
    return terms


def _mine_emerging_keywords(
    items: list[dict],
    model_heat_board: list[dict],
    detect_models,
) -> list[dict]:
    """Snowball-mine high-want/rising terms with per-item dedup, phrase-family collapse, and blacklist gating."""
    if not items:
        return []

    term_items: dict[str, set[str]] = defaultdict(set)
    term_wants: dict[str, int] = defaultdict(int)
    term_delta: dict[str, int] = defaultdict(int)
    term_display: dict[str, str] = {}

    for item in items:
        item_id = item["item_id"]
        wants = item["want_count"] if item["want_count"] is not None else 0
        delta = item["want_delta_24h"] if (item["want_delta_24h"] is not None and item["want_delta_24h"] > 0) else 0
        for raw_term in _extract_snowball_terms(item["title"]):
            key = normalize_term(raw_term)
            if not key or _is_blacklisted_term(key):
                continue
            if key not in term_display or len(raw_term) > len(term_display[key]):
                term_display[key] = raw_term
            if item_id not in term_items[key]:
                term_items[key].add(item_id)
                term_wants[key] += wants
                term_delta[key] += delta

    min_hits = 1 if len(items) <= 3 else min(5, max(2, math.ceil(len(items) * 0.15)))
    domain_norm = {normalize_term(p) for p in HIGH_SIGNAL_DOMAIN_PHRASES}

    # Gate candidates
    gated: list[tuple[str, frozenset[str], int, int]] = []
    for key, hit_set in term_items.items():
        hits = len(hit_set)
        wants = term_wants[key]
        delta = term_delta[key]
        is_domain = key in domain_norm
        if hits >= min_hits or (is_domain and hits >= 2) or (hits >= 2 and wants >= 20):
            gated.append((key, frozenset(hit_set), wants, delta))

    # Phrase-family deduplication: identical hit sets collapse to longest digit-free (or longest) term
    by_family: dict[frozenset[str], list[tuple[str, int, int]]] = defaultdict(list)
    for key, hit_frozen, wants, delta in gated:
        by_family[hit_frozen].append((key, wants, delta))

    representatives: list[tuple[str, int, int, int, bool]] = []
    for hit_frozen, members in by_family.items():
        best_key, best_wants, best_delta = max(
            members,
            key=lambda m: (
                int(m[0] in domain_norm),
                int(not any(ch.isdigit() for ch in m[0])),
                len(term_display[m[0]]),
                m[0],
            ),
        )
        representatives.append((best_key, len(hit_frozen), best_wants, best_delta, best_key in domain_norm))

    # Sort by demand + growth weight desc, then hits desc, then specificity
    representatives.sort(
        key=lambda r: (
            -(r[2] + r[3] * 2),
            -r[1],
            -int(r[4]),
            -len(term_display[r[0]]),
            r[0],
        )
    )

    # Substring deduplication: drop shorter fragment covered by already-selected longer term
    selected: list[dict] = []
    selected_norms: list[tuple[str, int]] = []
    for key, hits, wants, _delta, _is_dom in representatives:
        if any(
            key != prev_key and key in prev_key and prev_hits >= hits
            for prev_key, prev_hits in selected_norms
        ):
            continue
        display = term_display[key]
        cat: Literal["model", "business_model"] = "model" if detect_models(display) else "business_model"
        selected.append({
            "keyword": display,
            "source": "snowball",
            "item_hits": hits,
            "want_weight": wants,
            "category": cat,
        })
        selected_norms.append((key, hits))
        if len(selected) >= 12:
            break

    # Supplement from catalog keywords of detected models if snowball yields < 6
    if len(selected) < 6:
        used = {normalize_term(entry["keyword"]) for entry in selected}
        for model in model_heat_board:
            for kw in model["suggested_keywords"]:
                norm_kw = normalize_term(kw)
                if not norm_kw or norm_kw in used or _is_blacklisted_term(norm_kw):
                    continue
                used.add(norm_kw)
                selected.append({
                    "keyword": kw,
                    "source": "catalog",
                    "item_hits": model["item_count"],
                    "want_weight": model["want_total"],
                    "category": "model",
                })
                if len(selected) >= 12:
                    break
            if len(selected) >= 12:
                break

    return selected[:12]


def _load_window_items(conn: sqlite3.Connection, *, days: int, now: datetime) -> tuple[list[dict], int]:
    """Load deduplicated non-demo market items within window, excluding operator's own listings."""
    cutoff_iso = (now - timedelta(days=days)).isoformat()
    own_items = publication_item_ids(conn)

    rows = conn.execute(
        """
        WITH candidates AS (
            SELECT DISTINCT po.item_id
            FROM product_observations po
            JOIN collection_runs s ON s.id = po.run_id
            WHERE po.is_demo = 0
              AND s.is_demo = 0
              AND s.status = 'success'
              AND s.replayed_run_id IS NULL
              AND julianday(po.observed_at) >= julianday(?)
        )
        SELECT po.id, po.run_id, po.item_id, po.title, po.url, po.seller_id, po.price, po.price_fen,
               po.want_count, po.view_count, po.description, po.observed_at,
               cr.source AS sample_source, cr.trigger_type,
               (SELECT prior.observed_at
                FROM product_observations prior
                JOIN collection_runs origin ON origin.id = prior.run_id
                WHERE prior.item_id = po.item_id
                  AND prior.is_demo = 0
                  AND origin.is_demo = 0
                  AND origin.status = 'success'
                  AND origin.replayed_run_id IS NULL
                ORDER BY julianday(prior.observed_at) ASC, prior.id ASC
                LIMIT 1) AS first_seen_at
        FROM candidates c
        JOIN product_observations po ON po.item_id = c.item_id
        JOIN collection_runs cr ON cr.id = po.run_id
        WHERE po.is_demo = 0
          AND cr.is_demo = 0
          AND cr.status = 'success'
          AND cr.replayed_run_id IS NULL
          AND julianday(po.observed_at) >= julianday(?)
        ORDER BY po.item_id, julianday(po.observed_at) DESC, po.id DESC
        """,
        (cutoff_iso, cutoff_iso),
    ).fetchall()

    history: dict[str, list[dict]] = {}
    sources: set[str] = set()
    for row in rows:
        item_id = str(row["item_id"])
        if item_id in own_items:
            continue
        row_dict = dict(row)
        history.setdefault(item_id, []).append(row_dict)
        if row_dict["sample_source"]:
            sources.add(str(row_dict["sample_source"]))

    items: list[dict] = []
    for item_id, observations in history.items():
        latest = observations[0]
        wants_row = next((r for r in observations if r["want_count"] is not None), None)
        price_row = next((r for r in observations if _row_price_fen(r) is not None), None)
        views_row = next((r for r in observations if r["view_count"] is not None), None)
        seller_id = next((r["seller_id"] for r in observations if r["seller_id"]), None)
        description = next((r["description"] for r in observations if r["description"]), "") or ""

        want_count = int(wants_row["want_count"]) if wants_row is not None else None
        price_fen = _row_price_fen(price_row) if price_row is not None else None
        view_count = int(views_row["view_count"]) if views_row is not None else None
        want_delta_24h = _compute_item_want_delta(observations, now)

        want_growth_rate: float | None = None
        if want_delta_24h is not None and want_count is not None:
            baseline = max(want_count - want_delta_24h, 1)
            want_growth_rate = round(want_delta_24h / baseline, 4)

        first_seen_raw = latest["first_seen_at"] or latest["observed_at"]
        first_seen_dt = _parse_utc(first_seen_raw)
        is_new_item = (now - first_seen_dt) <= timedelta(hours=72)
        is_new_rising = is_new_item and ((want_count is not None and want_count >= 5) or (want_delta_24h is not None and want_delta_24h >= 3))

        if want_delta_24h is not None and want_delta_24h > 0:
            signal_tag = "24h飙升"
        elif is_new_rising:
            signal_tag = "新起量黑马"
        else:
            signal_tag = "高热存量"

        evidence = wants_row or latest
        items.append({
            "item_id": item_id,
            "title": str(latest["title"]).strip(),
            "listing_url": str(latest["url"]),
            "seller_id": str(seller_id) if seller_id else None,
            "description": str(description),
            "price_fen": price_fen,
            "want_count": want_count,
            "view_count": view_count,
            "want_delta_24h": want_delta_24h,
            "want_growth_rate": want_growth_rate,
            "is_new_item": is_new_item,
            "is_new_rising": is_new_rising,
            "signal_tag": signal_tag,
            "scope": str(evidence["sample_source"] or ""),
            "first_seen_at": response_timestamp(first_seen_raw),
            "observed_at": response_timestamp(latest["observed_at"]),
        })

    return items, len(sources)


def _top_item_brief(item: dict) -> dict:
    return {
        "item_id": item["item_id"],
        "title": item["title"],
        "listing_url": item["listing_url"],
        "want_count": item["want_count"],
        "want_delta_24h": item["want_delta_24h"],
        "price_fen": item["price_fen"],
    }


def _sort_top_items(items: list[dict], limit: int = 5) -> list[dict]:
    ranked = sorted(
        items,
        key=lambda item: (
            item["want_delta_24h"] if (item["want_delta_24h"] is not None and item["want_delta_24h"] > 0) else 0,
            1 if item["is_new_rising"] else 0,
            item["want_count"] if item["want_count"] is not None else -1,
            item["view_count"] if item["view_count"] is not None else -1,
            item["observed_at"],
            item["item_id"],
        ),
        reverse=True,
    )
    return [_top_item_brief(item) for item in ranked[:limit]]


def _build_model_heat_board(
    items: list[dict],
    registry: list[_DetectorModel],
) -> list[dict]:
    by_key = {m.model_key: m for m in registry}
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        for model_key in item["detected_model_keys"]:
            grouped[model_key].append(item)

    board: list[dict] = []
    for model_key, matched in grouped.items():
        spec = by_key[model_key]
        item_count = len(matched)
        seller_count = len({i["seller_id"] for i in matched if i["seller_id"]})
        known_wants = [i["want_count"] for i in matched if i["want_count"] is not None]
        want_total = sum(known_wants)
        avg_want_count = round(want_total / len(known_wants), 2) if known_wants else None
        want_delta_24h_total = sum(
            i["want_delta_24h"] for i in matched if i["want_delta_24h"] is not None and i["want_delta_24h"] > 0
        )
        new_item_count = sum(1 for i in matched if i["is_new_item"])

        sorted_prices = sorted(i["price_fen"] for i in matched if i["price_fen"] is not None)
        p25 = percentile_fen(sorted_prices, 0.25)
        p50 = percentile_fen(sorted_prices, 0.50)
        p75 = percentile_fen(sorted_prices, 0.75)

        heat_score = round(
            want_delta_24h_total * 3.0 + want_total * 0.5 + item_count * 4.0 + new_item_count * 3.0,
            2,
        )
        effective_sellers = seller_count if seller_count > 0 else max(item_count, 1)
        demand_per_seller = (want_total + want_delta_24h_total * 2.5) / (effective_sellers + 1.0)
        growth_bonus = math.log1p(want_delta_24h_total) * 12.0 + math.log1p(new_item_count) * 6.0
        saturation_factor = 1.0 / (1.0 + max(effective_sellers - 2, 0) * 0.15)
        opportunity_score = round(
            (demand_per_seller * 1.2 + growth_bonus) * saturation_factor + math.log1p(want_total) * 2.0,
            2,
        )

        board.append({
            "model_key": spec.model_key,
            "model_name": spec.model_name,
            "category": spec.category,
            "status": spec.status,
            "monitored_model_id": spec.monitored_model_id,
            "item_count": item_count,
            "seller_count": seller_count,
            "want_total": want_total,
            "avg_want_count": avg_want_count,
            "want_delta_24h_total": want_delta_24h_total,
            "new_item_count": new_item_count,
            "price_p25_fen": p25,
            "price_p50_fen": p50,
            "price_p75_fen": p75,
            "heat_score": heat_score,
            "opportunity_score": opportunity_score,
            "suggested_keywords": spec.suggested_keywords[:6] or [spec.model_name],
            "top_items": _sort_top_items(matched, limit=5),
        })

    board.sort(
        key=lambda m: (
            -m["heat_score"],
            -m["want_delta_24h_total"],
            -m["want_total"],
            -m["item_count"],
            m["model_name"],
        )
    )
    return board


def _build_business_models(items: list[dict]) -> list[dict]:
    total_items = len(items)
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        grouped[item["business_model"]].append(item)

    buckets: list[dict] = []
    for spec in BUSINESS_MODEL_SPECS:
        matched = grouped.get(spec.key, [])
        item_count = len(matched)
        seller_count = len({i["seller_id"] for i in matched if i["seller_id"]})
        known_wants = [i["want_count"] for i in matched if i["want_count"] is not None]
        want_total = sum(known_wants)
        avg_want_count = round(want_total / len(known_wants), 2) if known_wants else None
        want_delta_24h_total = sum(
            i["want_delta_24h"] for i in matched if i["want_delta_24h"] is not None and i["want_delta_24h"] > 0
        )
        sorted_prices = sorted(i["price_fen"] for i in matched if i["price_fen"] is not None)
        p50 = percentile_fen(sorted_prices, 0.50)
        price_range = [sorted_prices[0], sorted_prices[-1]] if sorted_prices else None
        share_ratio = round(item_count / total_items, 4) if total_items > 0 else 0.0

        buckets.append({
            "key": spec.key,
            "label": spec.label,
            "description": spec.description,
            "risk_level": spec.risk_level,
            "risk_note": spec.risk_note,
            "item_count": item_count,
            "seller_count": seller_count,
            "want_total": want_total,
            "avg_want_count": avg_want_count,
            "want_delta_24h_total": want_delta_24h_total,
            "price_p50_fen": p50,
            "price_range_fen": price_range,
            "share_ratio": share_ratio,
            "top_items": _sort_top_items(matched, limit=5),
        })

    buckets.sort(
        key=lambda b: (
            b["item_count"] == 0,
            -b["want_total"],
            -b["want_delta_24h_total"],
            -b["item_count"],
            b["key"] == "account_sharing",
        )
    )
    return buckets


def _build_recommended_models(
    model_heat_board: list[dict],
    registry: list[_DetectorModel],
) -> list[dict]:
    registry_by_key = {m.model_key: m for m in registry}
    candidates = [m for m in model_heat_board if m["status"] in ("unmonitored", "monitored")]
    candidates.sort(
        key=lambda m: (
            -m["opportunity_score"],
            -m["want_delta_24h_total"],
            -m["want_total"],
            0 if m["status"] == "unmonitored" else 1,
            -m["item_count"],
            m["model_name"],
        )
    )

    recommendations: list[dict] = []
    for entry in candidates[:6]:
        spec = registry_by_key[entry["model_key"]]
        status_note = "尚未加入模型库" if entry["status"] == "unmonitored" else "已加入监控但尚未接入交付"
        price_note = f"中位标价 ¥{entry['price_p50_fen'] / 100:.1f}" if entry["price_p50_fen"] is not None else "价格带待补充"
        if entry["want_delta_24h_total"] > 0:
            reason = (
                f"近 24h 想要新增 +{entry['want_delta_24h_total']}，累计 {entry['want_total']} 人想要，"
                f"仅 {entry['seller_count']} 位同行竞争（{price_note}），{status_note}，建议优先接入测款。"
            )
        else:
            reason = (
                f"累计 {entry['want_total']} 人想要（{entry['item_count']} 条样本 / {entry['seller_count']} 位卖家，"
                f"{price_note}），机会分 {entry['opportunity_score']:.1f}，{status_note}。"
            )

        aliases = [
            alias for alias in spec.aliases
            if normalize_term(alias) != normalize_term(entry["model_name"])
        ][:6]
        recommendations.append({
            "model_name": entry["model_name"],
            "category": entry["category"],
            "status": entry["status"],
            "monitored_model_id": entry["monitored_model_id"],
            "reason": reason,
            "want_total": entry["want_total"],
            "seller_count": entry["seller_count"],
            "want_delta_24h_total": entry["want_delta_24h_total"],
            "price_p50_fen": entry["price_p50_fen"],
            "suggested_aliases": aliases,
            "suggested_keywords": entry["suggested_keywords"][:6] or [entry["model_name"]],
        })
    return recommendations


def _build_recommended_services(business_models: list[dict], *, total_items: int) -> list[dict]:
    if total_items == 0:
        return []

    by_key = {b["key"]: b for b in business_models}
    observed = [
        by_key[key] for key in EXPANSION_SERVICE_KEYS
        if key in by_key and by_key[key]["item_count"] > 0
    ]
    observed.sort(
        key=lambda b: (
            -(b["want_delta_24h_total"] * 2 + b["want_total"] + b["item_count"] * 5),
            -b["want_total"],
            -b["item_count"],
            b["key"],
        )
    )

    recommendations: list[dict] = []
    if observed:
        for bucket in observed[:4]:
            spec = BUSINESS_MODEL_BY_KEY[bucket["key"]]
            fit_level: Literal["high", "medium"] = (
                "high"
                if (bucket["want_total"] >= 20 or bucket["want_delta_24h_total"] >= 5 or bucket["item_count"] >= 3)
                else "medium"
            )
            price_text = f"中位价 ¥{bucket['price_p50_fen'] / 100:.1f}" if bucket["price_p50_fen"] is not None else "价格带待验证"
            delta_text = f"，24h 新增 +{bucket['want_delta_24h_total']}" if bucket["want_delta_24h_total"] > 0 else ""
            reason = (
                f"已观测 {bucket['item_count']} 条同类商品、累计 {bucket['want_total']} 人想要{delta_text}（{price_text}），"
                "低合规风险且可与核心模型额度形成互补变现。"
            )
            recommendations.append({
                "business_model_key": bucket["key"],
                "service_name": spec.service_name,
                "fit_level": fit_level,
                "risk_level": spec.risk_level,
                "reason": reason,
                "suggested_entry": spec.suggested_entry,
                "price_p50_fen": bucket["price_p50_fen"],
                "want_total": bucket["want_total"],
                "item_count": bucket["item_count"],
                "example_titles": [item["title"] for item in bucket["top_items"][:3]],
            })
        return recommendations

    # If samples exist only in core API quota or high-risk accounts, recommend top 2 compliant expansion tracks.
    for key in ("custom_generation", "materials_prompts"):
        spec = BUSINESS_MODEL_BY_KEY[key]
        recommendations.append({
            "business_model_key": key,
            "service_name": spec.service_name,
            "fit_level": "medium",
            "risk_level": spec.risk_level,
            "reason": "当前样本集中在额度或其他赛道，建议通过扩展自动探索验证该低风险高毛利拓展方向。",
            "suggested_entry": spec.suggested_entry,
            "price_p50_fen": None,
            "want_total": 0,
            "item_count": 0,
            "example_titles": [],
        })
    return recommendations


def build_opportunity_discovery(db_path: Path, *, days: int = 7) -> dict:
    """Compute the full FishCompass Xianyu opportunity discovery radar."""
    now = datetime.now(UTC)
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        registry = _build_model_registry(conn)
        raw_items, total_sources = _load_window_items(conn, days=days, now=now)

    detect_models = _compile_model_detector(registry)
    name_by_key = {m.model_key: m.model_name for m in registry}

    for item in raw_items:
        detected_keys = detect_models(item["title"])
        item["detected_model_keys"] = detected_keys
        item["detected_models"] = [name_by_key[k] for k in detected_keys]
        bm_key = classify_business_model(item["title"], item["description"], item["scope"])
        item["business_model"] = bm_key
        item["business_model_label"] = BUSINESS_MODEL_BY_KEY[bm_key].label

    rising_sorted = sorted(
        raw_items,
        key=lambda item: (
            item["want_delta_24h"] if (item["want_delta_24h"] is not None and item["want_delta_24h"] > 0) else 0,
            1 if item["is_new_rising"] else 0,
            item["want_count"] if item["want_count"] is not None else -1,
            item["view_count"] if item["view_count"] is not None else -1,
            item["observed_at"],
            item["item_id"],
        ),
        reverse=True,
    )
    rising_listings = [
        {
            "item_id": item["item_id"],
            "title": item["title"],
            "listing_url": item["listing_url"],
            "price_fen": item["price_fen"],
            "want_count": item["want_count"],
            "view_count": item["view_count"],
            "want_delta_24h": item["want_delta_24h"],
            "want_growth_rate": item["want_growth_rate"],
            "is_new_rising": item["is_new_rising"],
            "signal_tag": item["signal_tag"],
            "detected_models": item["detected_models"],
            "business_model": item["business_model"],
            "business_model_label": item["business_model_label"],
            "scope": item["scope"],
            "first_seen_at": item["first_seen_at"],
            "observed_at": item["observed_at"],
        }
        for item in rising_sorted[:30]
    ]

    model_heat_board = _build_model_heat_board(raw_items, registry)
    business_models = _build_business_models(raw_items)
    recommended_models = _build_recommended_models(model_heat_board, registry)
    recommended_services = _build_recommended_services(business_models, total_items=len(raw_items))
    emerging_keywords = _mine_emerging_keywords(raw_items, model_heat_board, detect_models)

    summary = {
        "total_items": len(raw_items),
        "total_sources": total_sources,
        "items_with_growth": sum(
            1 for item in raw_items if item["want_delta_24h"] is not None and item["want_delta_24h"] > 0
        ),
        "detected_models_count": len(model_heat_board),
        "unmonitored_opportunity_models": sum(
            1 for m in model_heat_board if m["status"] == "unmonitored"
        ),
        "business_models_count": sum(1 for b in business_models if b["item_count"] > 0),
    }

    return {
        "window_days": days,
        "generated_at": utc_now_iso(),
        "summary": summary,
        "rising_listings": rising_listings,
        "model_heat_board": model_heat_board,
        "business_models": business_models,
        "recommended_models_to_launch": recommended_models,
        "recommended_services_to_expand": recommended_services,
        "emerging_keywords": emerging_keywords,
    }


def _recent_browser_scans(conn: sqlite3.Connection) -> dict[str, datetime]:
    rows = conn.execute(
        """
        SELECT source, MAX(COALESCE(observed_at, finished_at)) AS last_scanned_at
        FROM collection_runs
        WHERE trigger_type = ?
          AND source LIKE 'browser-search:%'
          AND is_demo = 0
          AND status = 'success'
        GROUP BY source
        """,
        (BROWSER_MARKET,),
    ).fetchall()
    scanned: dict[str, datetime] = {}
    for row in rows:
        raw_kw = str(row["source"]).removeprefix("browser-search:")
        norm = normalize_term(raw_kw)
        if norm and row["last_scanned_at"]:
            scanned[norm] = _parse_utc(str(row["last_scanned_at"]))
    return scanned


def _interleave_candidates(
    model_pool: list[dict],
    bm_pool: list[dict],
    snowball_pool: list[dict],
    *,
    mode: ExploreMode,
) -> list[dict]:
    if mode == "models":
        raw_streams = [
            model_pool,
            [c for c in snowball_pool if c["target_category"] == "model"],
        ]
    elif mode == "business_models":
        raw_streams = [
            bm_pool,
            [c for c in snowball_pool if c["target_category"] == "business_model"],
        ]
    else:
        raw_streams = [model_pool, bm_pool, snowball_pool]

    # Round-robin interleave so mixed batches cover models, business models, and snowball hits cleanly.
    merged: list[dict] = []
    seen: set[str] = set()
    indices = [0] * len(raw_streams)
    pattern = [0, 1, 0, 1, 2] if mode == "all" else [0, 0, 1]
    while any(indices[i] < len(raw_streams[i]) for i in range(len(raw_streams))):
        progressed = False
        for stream_idx in pattern:
            if stream_idx >= len(raw_streams):
                continue
            while indices[stream_idx] < len(raw_streams[stream_idx]):
                cand = raw_streams[stream_idx][indices[stream_idx]]
                indices[stream_idx] += 1
                norm = normalize_term(cand["keyword"])
                if not norm or norm in seen or _is_blacklisted_term(norm):
                    continue
                seen.add(norm)
                merged.append(cand)
                progressed = True
                break
        if not progressed:
            break
    return merged


def build_explore_plan(db_path: Path, payload: ExplorePlanRequest) -> dict:
    """Plan the next batch of Xianyu search keywords for the Edge auto-explorer."""
    now = datetime.now(UTC)
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        scanned_map = _recent_browser_scans(conn)
        registry = _build_model_registry(conn)
        raw_items, _ = _load_window_items(conn, days=14, now=now)

    detect_models = _compile_model_detector(registry)
    name_by_key = {m.model_key: m.model_name for m in registry}
    for item in raw_items:
        item["detected_model_keys"] = detect_models(item["title"])
        item["detected_models"] = [name_by_key[k] for k in item["detected_model_keys"]]
    model_heat_board = _build_model_heat_board(raw_items, registry)
    emerging = _mine_emerging_keywords(raw_items, model_heat_board, detect_models)

    # 1. Model seed pool: unmonitored/priority model seeds + DB monitored model keywords
    monitored_model_keys = {m.model_key for m in registry if m.status != "unmonitored"}
    model_pool: list[dict] = []
    seen_model_norms: set[str] = set()
    for kw, reason in PRIORITY_MODEL_SEEDS:
        norm = normalize_term(kw)
        if norm and norm not in seen_model_norms:
            seen_model_norms.add(norm)
            matched_keys = detect_models(kw)
            is_unmonitored = not any(k in monitored_model_keys for k in matched_keys)
            prefix = "未监控新机会模型：" if is_unmonitored else "重点模型热度巡航："
            model_pool.append({
                "keyword": kw,
                "category": "model",
                "target_category": "model",
                "reason": f"{prefix}{reason}",
                "priority_boost": 1 if is_unmonitored else 0,
            })

    for entry in registry:
        if entry.status == "unmonitored":
            continue
        for kw in entry.suggested_keywords[:2]:
            norm = normalize_term(kw)
            if norm and norm not in seen_model_norms and not _is_blacklisted_term(norm):
                seen_model_norms.add(norm)
                model_pool.append({
                    "keyword": kw,
                    "category": "model",
                    "target_category": "model",
                    "reason": f"监控模型「{entry.model_name}」定期更新市场热度与价格带",
                    "priority_boost": 0,
                })

    # Prioritize unmonitored models first, and never-scanned / stalest first within same tier
    model_pool.sort(
        key=lambda c: (
            -c["priority_boost"],
            1 if normalize_term(c["keyword"]) in scanned_map else 0,
            scanned_map.get(normalize_term(c["keyword"]), datetime.min.replace(tzinfo=UTC)),
        )
    )

    # 2. Business model seed pool (strictly compliant monetization tracks)
    bm_pool: list[dict] = [
        {
            "keyword": kw,
            "category": "business_model",
            "target_category": "business_model",
            "reason": reason,
        }
        for kw, reason in BUSINESS_MODEL_SEEDS
    ]

    # 3. Snowball emerging keyword pool from recent high-want observations
    snowball_pool: list[dict] = []
    for em in emerging:
        if em["source"] != "snowball":
            continue
        if em["item_hits"] < 2 and em["want_weight"] < 20:
            continue
        raw_kw = em["keyword"]
        norm_kw = normalize_term(raw_kw)
        if em["category"] == "business_model" and not detect_models(raw_kw) and not any(
            marker in norm_kw for marker in _AI_SCOPED_SNOWBALL_MARKERS
        ):
            query_kw = f"AI {raw_kw}"
        else:
            query_kw = raw_kw
        snowball_pool.append({
            "keyword": query_kw,
            "category": "snowball",
            "target_category": em["category"],
            "reason": f"滚雪球挖词命中 {em['item_hits']} 条热门样本（想要权重 {em['want_weight']}），继续扩展细分机会",
        })

    pool = _interleave_candidates(model_pool, bm_pool, snowball_pool, mode=payload.mode)
    total_pool_size = len(pool)

    cutoff_delta = timedelta(hours=payload.exclude_recent_hours)
    fresh: list[dict] = []
    recent: list[tuple[datetime, dict]] = []

    for cand in pool:
        last_dt = scanned_map.get(normalize_term(cand["keyword"]))
        if payload.exclude_recent_hours > 0 and last_dt is not None and (now - last_dt) < cutoff_delta:
            recent.append((last_dt, cand))
        else:
            fresh.append(cand)

    skipped_recent_count = len(recent)
    if fresh:
        chosen = [
            {"keyword": c["keyword"], "category": c["category"], "reason": c["reason"]}
            for c in fresh[: payload.max_keywords]
        ]
    else:
        # All keywords were scanned recently -> return stalest ones with clear note so user can run on demand.
        recent.sort(key=lambda pair: pair[0])
        chosen = [
            {
                "keyword": c["keyword"],
                "category": c["category"],
                "reason": f"{c['reason']}（近 {payload.exclude_recent_hours}h 均已扫描，按最久未扫优先复探）",
            }
            for _ts, c in recent[: payload.max_keywords]
        ]

    return {
        "mode": payload.mode,
        "keywords": chosen,
        "skipped_recent_count": skipped_recent_count,
        "total_pool_size": total_pool_size,
    }


def _call_discovery_llm(db_path: Path, system_prompt: str, user_payload: dict) -> tuple[dict, str] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT base_url, api_key, model_name FROM ai_settings WHERE id = 1").fetchone()
    if row is None or not str(row["api_key"] or "").strip():
        return None

    client_kwargs: dict[str, str] = {"api_key": str(row["api_key"]).strip()}
    if str(row["base_url"] or "").strip():
        client_kwargs["base_url"] = str(row["base_url"]).strip()
    model_name = str(row["model_name"] or "deepseek-chat").strip() or "deepseek-chat"
    client = OpenAI(**client_kwargs)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]
    try:
        try:
            resp = client.chat.completions.create(
                model=model_name,
                temperature=0.4,
                response_format={"type": "json_object"},
                messages=messages,
            )
        except Exception:
            resp = client.chat.completions.create(
                model=model_name,
                temperature=0.4,
                messages=messages,
            )
        raw = (resp.choices[0].message.content or "").strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL)
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed, f"openai:{model_name}"
    except Exception:
        return None
    return None


def _heuristic_ai_brief(discovery: dict, plan: dict) -> dict:
    summary = discovery["summary"]
    rec_models = discovery["recommended_models_to_launch"]
    rec_services = discovery["recommended_services_to_expand"]
    bm_by_key = {b["key"]: b for b in discovery["business_models"]}
    next_kws = [entry["keyword"] for entry in plan["keywords"][:6]]

    if summary["total_items"] == 0:
        return {
            "generator_source": "heuristic_radar",
            "headline": f"近 {discovery['window_days']} 天暂无闲鱼市场观测样本，建议先启动 Edge 扩展自动探索商机。",
            "model_launch_advice": [
                "暂未采集到模型样本，建议优先用 Edge 扩展扫描「可灵 视频生成」「Veo3」「Claude Code 接入」「DeepSeek API」建立热度基线。",
            ],
            "service_expansion_advice": [
                "除模型 API 额度外，建议同步探查「AI 视频代生成」「AI 提示词 资料」「ComfyUI 部署」三类低风险高复购副线。",
            ],
            "risk_reminders": [
                "严禁切入成品账号倒卖、会员拼车合租、代充或网络代理辅助等高封号违规模式。",
                "上架前须确认上游商业转售权限与闲鱼类目资质，避免出现「无限额度」「加微信」等违规表述。",
            ],
            "next_explore_keywords": next_kws,
        }

    top_model = discovery["model_heat_board"][0] if discovery["model_heat_board"] else None
    top_service = rec_services[0] if rec_services else None
    headline_parts = [f"近 {discovery['window_days']} 天共监测 {summary['total_items']} 条样本"]
    if top_model:
        headline_parts.append(f"最热模型为「{top_model['model_name']}」（想要 {top_model['want_total']}）")
    if summary["unmonitored_opportunity_models"] > 0:
        headline_parts.append(f"发现 {summary['unmonitored_opportunity_models']} 个未监控新机会模型")
    if top_service and top_service["item_count"] > 0:
        headline_parts.append(f"首选拓展服务为「{top_service['service_name']}」")
    headline = "，".join(headline_parts) + "。"

    model_advice: list[str] = []
    for rec in rec_models[:3]:
        p50 = f"中位价 ¥{rec['price_p50_fen'] / 100:.1f}" if rec["price_p50_fen"] is not None else "价格带待测"
        delta_part = f"，24h 新增 +{rec['want_delta_24h_total']}" if rec["want_delta_24h_total"] > 0 else ""
        model_advice.append(
            f"优先评估「{rec['model_name']}」：累计 {rec['want_total']} 人想要{delta_part}，仅 {rec['seller_count']} 位卖家（{p50}），可用关键词「{rec['suggested_keywords'][0]}」快速测款。"
        )
    if not model_advice:
        model_advice.append("当前热门模型大多已接入，建议通过扩展自动探索继续挖掘未覆盖的新兴模型。")

    service_advice: list[str] = []
    for svc in rec_services[:3]:
        p50 = f"中位价 ¥{svc['price_p50_fen'] / 100:.1f}" if svc["price_p50_fen"] is not None else "客单待测"
        service_advice.append(
            f"拓展「{svc['service_name']}」（{svc['item_count']} 条样本 / {svc['want_total']} 想要 / {p50}）：{svc['suggested_entry']}"
        )
    if not service_advice:
        service_advice.append("建议结合已接入模型推出按条代生成与行业提示词资料包，提升单客毛利。")

    risk_reminders: list[str] = []
    acct = bm_by_key.get("account_sharing")
    if acct and acct["item_count"] > 0:
        risk_reminders.append(
            f"高风险预警：样本中检测到 {acct['item_count']} 条成品账号/会员拼车类商品（占比 {acct['share_ratio'] * 100:.1f}%），封号与违规下架风险极高，已从推荐服务中自动排除。"
        )
    else:
        risk_reminders.append("合规底线：严禁切入成品账号、共享号、会员拼车合租与代充模式，坚持做合规技术服务与原创资料。")
    risk_reminders.append("文案与履约提醒：禁止承诺「无限额度/永久免费/翻墙免翻」及站外微信引流，所有售价、限制与售后规则须在交付方案中提前确认。")

    return {
        "generator_source": "heuristic_radar",
        "headline": headline,
        "model_launch_advice": model_advice,
        "service_expansion_advice": service_advice,
        "risk_reminders": risk_reminders,
        "next_explore_keywords": next_kws,
    }


def _clean_string_list(raw: object, *, limit: int, filter_blacklist: bool = False) -> list[str]:
    if not isinstance(raw, list):
        return []
    result: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        if filter_blacklist and _is_blacklisted_term(text):
            continue
        result.append(text[:240])
        if len(result) >= limit:
            break
    return result


def generate_discovery_ai_brief(db_path: Path, payload: DiscoveryAiBriefRequest) -> dict:
    """Synthesize an executive Xianyu business opportunity brief using AI or deterministic fallback."""
    discovery = build_opportunity_discovery(db_path, days=payload.days)
    plan = build_explore_plan(
        db_path,
        ExplorePlanRequest(mode="all", max_keywords=6, exclude_recent_hours=6),
    )
    fallback = _heuristic_ai_brief(discovery, plan)

    if not payload.use_ai or discovery["summary"]["total_items"] == 0:
        return fallback

    system_prompt = (
        "你是资深闲鱼 AI 虚拟商品与技术服务选品战略顾问。"
        "基于提供的闲鱼热度雷达数据（模型热度榜、商业模式拆解、增速飙升商品与待探索词），"
        "输出简洁、可落地的中文商业研判。硬性合规要求：严禁建议售卖成品账号、会员拼车、代充、破解、翻墙或引导加微信；"
        "必须明确提醒高风险模式并优先推荐合规模型接入与高毛利拓展服务。"
        "仅返回 JSON 对象，字段必须严格为："
        "{\"headline\": str, \"model_launch_advice\": [str], \"service_expansion_advice\": [str], "
        "\"risk_reminders\": [str], \"next_explore_keywords\": [str]}。"
    )
    llm_input = {
        "window_days": discovery["window_days"],
        "summary": discovery["summary"],
        "top_rising": discovery["rising_listings"][:8],
        "top_models": [
            {
                "model_name": m["model_name"],
                "category": m["category"],
                "status": m["status"],
                "item_count": m["item_count"],
                "seller_count": m["seller_count"],
                "want_total": m["want_total"],
                "want_delta_24h_total": m["want_delta_24h_total"],
                "price_p50_fen": m["price_p50_fen"],
                "opportunity_score": m["opportunity_score"],
            }
            for m in discovery["model_heat_board"][:10]
        ],
        "business_models": [
            {
                "key": b["key"],
                "label": b["label"],
                "risk_level": b["risk_level"],
                "item_count": b["item_count"],
                "want_total": b["want_total"],
                "price_p50_fen": b["price_p50_fen"],
                "share_ratio": b["share_ratio"],
            }
            for b in discovery["business_models"]
        ],
        "recommended_models_to_launch": discovery["recommended_models_to_launch"][:5],
        "recommended_services_to_expand": discovery["recommended_services_to_expand"][:4],
        "candidate_explore_keywords": [k["keyword"] for k in plan["keywords"][:8]],
    }

    ai_res = _call_discovery_llm(db_path, system_prompt, llm_input)
    if ai_res is None:
        return fallback

    parsed, source = ai_res
    headline = str(parsed.get("headline") or "").strip()[:200]
    model_advice = _clean_string_list(parsed.get("model_launch_advice"), limit=5)
    service_advice = _clean_string_list(parsed.get("service_expansion_advice"), limit=5)
    risk_reminders = _clean_string_list(parsed.get("risk_reminders"), limit=4)
    next_keywords = _clean_string_list(parsed.get("next_explore_keywords"), limit=8, filter_blacklist=True)

    if not headline or (not model_advice and not service_advice):
        return fallback

    return {
        "generator_source": source,
        "headline": headline,
        "model_launch_advice": model_advice or fallback["model_launch_advice"],
        "service_expansion_advice": service_advice or fallback["service_expansion_advice"],
        "risk_reminders": risk_reminders or fallback["risk_reminders"],
        "next_explore_keywords": next_keywords or fallback["next_explore_keywords"],
    }
