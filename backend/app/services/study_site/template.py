"""固定模板：把结构化 `site.json` 渲染为自包含离线 HTML。

设计约束：
- 页面结构、CSS、JS 全部由本模板决定；模型只提供结构化内容字段；
- 所有 Markdown 先经过 `markdown-it-py`（禁用原始 HTML、链接、图片语法），
  再由模板渲染题目、图片、速查卡与折叠答案；
- CSS 内联，KaTeX JS、CSS 与全部 woff2 字体 base64 内嵌，不依赖任何 CDN/外网；
- 页面不执行模型生成的代码；导入的包也只用固定模板重新渲染，不信任其中的 index.html。
"""

from __future__ import annotations

import base64
import hashlib
import html
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from markdown_it import MarkdownIt

from app.schemas.study_site import (
    StudyBlock,
    StudyQuestion,
    StudyReviewItem,
    StudySection,
    StudySiteContent,
)
from app.services.study_site.errors import StudySiteGenerationError
from app.services.study_site.source import sniff_image

_MODULE_DIR = Path(__file__).resolve().parent
_TEMPLATE_DIR = _MODULE_DIR / "templates"
_VENDOR_DIR = _MODULE_DIR / "vendor" / "katex"
_CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
    "font-src data:; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
)
PAGE_CSP = _CSP


@lru_cache(maxsize=1)
def _markdown() -> MarkdownIt:
    """创建禁用了原始 HTML、链接与图片语法的 Markdown 渲染器。"""
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.disable(["image", "link"])
    return md


def _math_html(tex: str, *, display: bool) -> str:
    escaped_tex = html.escape(tex.strip(), quote=True)
    if display:
        return (
            '<div class="math-display" data-math-tex="'
            + escaped_tex
            + '" data-display="1">'
            + html.escape(tex.strip())
            + "</div>"
        )
    return (
        '<span class="math-inline" data-math-tex="'
        + escaped_tex
        + '" data-display="0">'
        + html.escape(tex.strip())
        + "</span>"
    )


def _render_safe_markdown(text: str, *, inline_only: bool = False) -> str:
    """保护代码与数学公式后渲染 Markdown；输出永远是模板可控的安全 HTML。"""
    source = text or ""
    seed = hashlib.sha1(source.encode("utf-8")).hexdigest()[:10]
    prefix = f"XMTOKEN{seed}Z"
    counter = 0
    replacements: dict[str, str] = {}

    def token(value_html: str) -> str:
        nonlocal counter
        key = f"{prefix}{counter}END"
        counter += 1
        replacements[key] = value_html
        return key

    working = source
    if not inline_only:

        def _code_block(match: re.Match[str]) -> str:
            language = (match.group(1) or "").strip().lower()
            raw = match.group(2) or ""
            cls = (
                f' class="language-{html.escape(language, quote=True)}"'
                if re.fullmatch(r"[a-z0-9_+-]{1,20}", language)
                else ""
            )
            return "\n\n" + token(f"<pre><code{cls}>{html.escape(raw)}</code></pre>") + "\n\n"

        working = re.sub(r"```([^\n`]*)\n(.*?)```", _code_block, working, flags=re.DOTALL)
        working = re.sub(r"~~~([^\n`]*)\n(.*?)~~~", _code_block, working, flags=re.DOTALL)

    def _inline_code(match: re.Match[str]) -> str:
        return token(f"<code>{html.escape(match.group(1) or '')}</code>")

    working = re.sub(r"`([^`\n]+)`", _inline_code, working)

    if not inline_only:

        def _display_math(match: re.Match[str]) -> str:
            tex = match.group(1) if match.group(1) is not None else match.group(2)
            return "\n\n" + token(_math_html(tex or "", display=True)) + "\n\n"

        working = re.sub(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", _display_math, working, flags=re.DOTALL)

    def _inline_math(match: re.Match[str]) -> str:
        tex = match.group(1) if match.group(1) is not None else match.group(2)
        return token(_math_html(tex or "", display=False))

    working = re.sub(r"(?<!\\)\$(?!\$)([^$\n]+?)(?<!\\)\$|\\\((.+?)\\\)", _inline_math, working)

    md = _markdown()
    rendered = md.renderInline(working) if inline_only else md.render(working)
    # MarkdownIt 对 token 中的下划线不做特殊处理；直接替换为已转义的 HTML。
    for key, value_html in replacements.items():
        if not inline_only and value_html.startswith(('<div class="math-display"', "<pre>")):
            # 使用函数替换：value_html 是公式/代码 HTML，含 TeX 反斜杠（如 \frac、\Delta），
            # 若作为 re.sub 的替换字符串会被当作转义序列（\f、\D 等）而出错或被改写。
            rendered = re.sub(
                rf"<p>\s*{re.escape(key)}\s*</p>",
                lambda _match, html_value=value_html: html_value,
                rendered,
            )
        rendered = rendered.replace(key, value_html)
    return rendered


def _plain(text: str, *, limit: int | None = None) -> str:
    """把 Markdown/LaTeX 标记压成纯文本，用于属性与无障碍标签。"""
    cleaned = re.sub(
        r"\$\$(.+?)\$\$|\\\[(.+?)\\\]",
        lambda m: " " + (m.group(1) or m.group(2) or "") + " ",
        text or "",
    )
    cleaned = re.sub(
        r"\$(.+?)\$|\\\((.+?)\\\)", lambda m: " " + (m.group(1) or m.group(2) or "") + " ", cleaned
    )
    cleaned = re.sub(r"`([^`]*)`", r"\1", cleaned)
    cleaned = re.sub(r"[*_#>`~]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if limit is not None and len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned


@lru_cache(maxsize=1)
def _katex_resources() -> tuple[str, str, str, str]:
    """读取并内嵌 KaTeX JS/CSS 与全部 woff2 字体（仅 woff2 被写入 src）。"""
    try:
        katex_js = (_VENDOR_DIR / "katex.min.js").read_text(encoding="utf-8")
        katex_css = (_VENDOR_DIR / "katex.min.css").read_text(encoding="utf-8")
        fonts_dir = _VENDOR_DIR / "fonts"
        font_files = {path.name: path for path in fonts_dir.glob("*.woff2")}
        # 去掉 woff / ttf 回退源，避免离线时出现无效路径；仅保留内嵌 woff2。
        katex_css = re.sub(r",\s*url\(fonts/[^)]+\.woff\)\s*format\([^)]*\)", "", katex_css)
        katex_css = re.sub(r",\s*url\(fonts/[^)]+\.ttf\)\s*format\([^)]*\)", "", katex_css)
        missing: set[str] = set()

        def _embed_font(match: re.Match[str]) -> str:
            name = match.group(1)
            path = font_files.get(name)
            if path is None:
                missing.add(name)
                return ""
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            return f'url(data:font/woff2;base64,{encoded}) format("woff2")'

        katex_css = re.sub(r"url\(fonts/([^)]+\.woff2)\)\s*format\([^)]*\)", _embed_font, katex_css)
        if missing:
            raise StudySiteGenerationError(
                f"离线公式字体资源缺失（{len(missing)} 个），无法渲染学习网页"
            )
        if "url(fonts/" in katex_css or "http://" in katex_css or "https://" in katex_css:
            raise StudySiteGenerationError("离线公式样式仍包含外部资源引用，已拒绝渲染")
    except OSError as exc:
        raise StudySiteGenerationError("离线公式渲染资源不完整，无法渲染学习网页") from exc
    site_css = (_TEMPLATE_DIR / "site.css").read_text(encoding="utf-8")
    site_js = (_TEMPLATE_DIR / "site.js").read_text(encoding="utf-8")
    return katex_js, katex_css, site_css, site_js


def _toc_html(content: StudySiteContent) -> str:
    items: list[str] = []
    for index, section in enumerate(content.sections, start=1):
        question_count = sum(len(block.questions) for block in section.blocks) + len(
            section.leading_questions
        )
        count = f'<span class="toc-count">{question_count} 题</span>' if question_count else ""
        items.append(
            f'<li><a href="#chapter-{index}"><span class="toc-no">{index:02d}</span>'
            f"<span>{_render_safe_markdown(section.title, inline_only=True)}</span>{count}</a></li>"
        )
    items.append(
        '<li><a href="#quick-review"><span class="toc-no">★</span><span>考前速查卡</span></a></li>'
    )
    return '<ul class="toc-list">' + "".join(items) + "</ul>"


def _render_image(block: StudyBlock, image_index: int, assets: Mapping[str, bytes]) -> str:
    image = block.images[image_index]
    data = assets.get(image.asset_path)
    if data is None:
        raise StudySiteGenerationError("学习网页引用的图片资源缺失，无法渲染")
    media_type = sniff_image(data)
    if media_type is None:
        raise StudySiteGenerationError("学习网页引用的图片格式不受支持，无法渲染")
    encoded = base64.b64encode(data).decode("ascii")
    caption_html = (
        _render_safe_markdown(image.caption, inline_only=True) if image.caption else "原资料插图"
    )
    return (
        f'<figure class="source-figure"><img src="data:{media_type};base64,{encoded}" '
        f'alt="{html.escape(_plain(image.caption) or "原资料插图", quote=True)}" loading="lazy">'
        f'<figcaption>{caption_html}<span class="source-anchor">'
        f"{html.escape(image.source_label)}</span></figcaption></figure>"
    )


def _render_question(question: StudyQuestion) -> str:
    number = question.number
    options_html = ""
    if question.options:
        choices = "".join(
            f"<li>{_render_safe_markdown(option, inline_only=True)}</li>"
            for option in question.options
        )
        options_html = f'<ol class="choices" aria-label="题目选项">{choices}</ol>'
    source_answer_html = ""
    if question.has_source_answer and question.source_answer:
        source_answer_html = (
            '<div class="source-answer"><span class="source-answer-label">原资料自带答案</span>'
            + _render_safe_markdown(question.source_answer)
            + "</div>"
        )
    if question.conflicts_with_source_answer:
        check_html = (
            '<div class="conflict-warning">AI 解答与原资料自带答案可能存在冲突，'
            "请优先核对原资料、教材或任课教师的说明。</div>"
        )
    elif question.has_source_answer:
        check_html = (
            '<p class="check-hint">原资料自带答案，请先与下方 AI 解答对照核对，再决定是否采用。</p>'
        )
    else:
        check_html = ""
    note_html = ""
    if question.solution.check_note:
        note_html = (
            '<p class="answer-note"><strong>核对提示：</strong>'
            + _render_safe_markdown(question.solution.check_note, inline_only=True)
            + "</p>"
        )
    placement_html = ""
    if question.placement_note:
        placement_html = (
            '<p class="placement-note">' + html.escape(question.placement_note) + "</p>"
        )
    steps = "".join(
        f"<li>{_render_safe_markdown(step, inline_only=True)}</li>"
        for step in question.solution.steps
    )
    return (
        f'<article class="exam-card" id="exam-{number}" aria-label="原题 {number}">'
        '<div class="exam-head"><span class="exam-tag">原题 · 练习</span>'
        f'<span class="exam-skill">{html.escape(question.source_label)}</span></div>'
        f'<div class="exam-stem">{_render_safe_markdown(question.stem)}</div>'
        f"{options_html}{placement_html}"
        '<details class="exam-answer">'
        '<summary><span class="summary-main">查看 AI 解答</span>'
        '<span class="summary-hint">答案已预生成 · 点击展开</span></summary>'
        '<div class="answer-body">'
        f"{source_answer_html}{check_html}"
        '<span class="ai-answer-label">AI 预生成解答 · 请自行核对原文</span>'
        '<p class="answer-final"><strong>答案：</strong>'
        f"{_render_safe_markdown(question.solution.answer, inline_only=True)}</p>"
        f'<ol class="answer-steps">{steps}</ol>'
        f"{note_html}</div></details></article>"
    )


def _render_block(
    section: StudySection,
    section_index: int,
    block_index: int,
    assets: Mapping[str, bytes],
) -> str:
    block = section.blocks[block_index]
    key_html = "".join(
        f"<li>{_render_safe_markdown(point, inline_only=True)}</li>" for point in block.key_points
    )
    pitfalls_html = ""
    if block.pitfalls:
        pitfall_items = "".join(
            f"<li>{_render_safe_markdown(point, inline_only=True)}</li>" for point in block.pitfalls
        )
        pitfalls_html = (
            '<div class="insight pitfalls"><h4>易错提醒</h4><ul>' + pitfall_items + "</ul></div>"
        )
    images_html = "".join(_render_image(block, i, assets) for i in range(len(block.images)))
    card = (
        f'<article class="knowledge-card" id="block-{section_index + 1}-{block_index + 1}">'
        '<div class="block-head">'
        f'<span class="block-num">知识点 {section_index + 1}.{block_index + 1}</span>'
        f'<span class="source-anchor">{html.escape(block.source_label)}</span></div>'
        f"<h3>{_render_safe_markdown(block.title, inline_only=True)}</h3>"
        '<div class="why"><span class="why-label">先想一个问题</span>'
        f'<div class="why-body">{_render_safe_markdown(block.why)}</div></div>'
        f'<div class="prose">{_render_safe_markdown(block.explanation)}</div>'
        f'<div class="insights"><div class="insight"><h4>关键结论</h4><ul>{key_html}</ul></div>'
        f"{pitfalls_html}</div>"
        f"{images_html}</article>"
    )
    if not block.questions:
        return f'<div class="unit">{card}</div>'
    questions_html = "".join(_render_question(question) for question in block.questions)
    return (
        '<div class="unit">'
        + card
        + '<div class="exam-divider"><span>学完上面的讲解，再做紧邻原资料的题</span></div>'
        + questions_html
        + "</div>"
    )


def _render_section(section: StudySection, section_index: int, assets: Mapping[str, bytes]) -> str:
    blocks_html = "".join(
        _render_block(section, section_index, index, assets) for index in range(len(section.blocks))
    )
    intro_html = (
        f'<div class="chapter-intro">{_render_safe_markdown(section.intro)}</div>'
        if section.intro.strip()
        else ""
    )
    missing_html = (
        f'<p class="image-missing">{html.escape(section.missing_image_note)}</p>'
        if section.missing_image_note
        else ""
    )
    leading_html = ""
    if section.leading_questions:
        questions_html = "".join(
            _render_question(question) for question in section.leading_questions
        )
        if section.blocks:
            divider = '<div class="exam-divider"><span>章节开头的原题 · 保留原位置</span></div>'
        else:
            divider = (
                '<div class="exam-divider"><span>原资料以练习为主 · 答案由 AI 预生成</span></div>'
            )
        leading_html = f'<div class="unit">{divider}{questions_html}</div>'
    count = sum(len(block.questions) for block in section.blocks) + len(section.leading_questions)
    question_meta = f" · 原题 {count} 道" if count else ""
    return (
        f'<section class="chapter" id="chapter-{section_index + 1}" '
        f'aria-label="第 {section_index + 1} 章">'
        '<div class="chapter-head">'
        f'<span class="chapter-index">{section_index + 1:02d}</span>'
        f"<h2>{_render_safe_markdown(section.title, inline_only=True)}</h2></div>"
        f'<div class="chapter-meta"><span>知识点 {len(section.blocks)} 个{question_meta}</span>'
        f'<span class="source-anchor">{html.escape(section.source_label)}</span></div>'
        f"{intro_html}{missing_html}{leading_html}{blocks_html}</section>"
    )


def _review_items(content: StudySiteContent) -> list[StudyReviewItem]:
    if content.quick_review:
        return content.quick_review
    items: list[StudyReviewItem] = []
    for section in content.sections:
        for block in section.blocks:
            text = "；".join(block.key_points[:2])
            if block.pitfalls:
                text += "。易错提醒：" + block.pitfalls[0]
            if len(text) > 1000:
                text = text[:999] + "…"
            items.append(StudyReviewItem(title=block.title[:120], text=text))
    return items[:80]


def render_site_html(content: StudySiteContent, assets: Mapping[str, bytes]) -> str:
    """用固定模板渲染自包含离线 HTML（CSS/JS/公式字体/图片全部内嵌）。"""
    katex_js, katex_css, site_css, site_js = _katex_resources()
    title = html.escape(content.title)
    notice = html.escape(content.meta.notice)
    knowledge_count = content.knowledge_count()
    question_count = content.question_count()
    reading_chars = sum(
        len(block.explanation) for section in content.sections for block in section.blocks
    )
    reading_chars += sum(
        len(question.stem)
        + len(question.solution.answer)
        + sum(len(s) for s in question.solution.steps)
        for question in (
            [q for block in content.sections for b in block.blocks for q in b.questions]
            + [q for section in content.sections for q in section.leading_questions]
        )
    )
    reading_minutes = max(1, round(reading_chars / 420))
    source_line = (
        '<p class="hero-source">底稿：'
        + html.escape(content.source_name)
        + " · 来源页码/源块仅作轻量核对锚点，正文不是原文摘录。</p>"
        if content.source_name
        else '<p class="hero-source">正文由原资料重新组织，不是原文摘录；来源锚点仅作轻量核对。</p>'
    )
    toc = _toc_html(content)
    toc_foot = (
        '<p class="toc-foot">答案默认折叠，点击“查看 AI 解答”展开。'
        "题目保持原资料的相邻关系，不另设题库。</p>"
        if question_count
        else '<p class="toc-foot">没有识别到原资料题目时不会伪造题目；每个知识块仍可独立阅读。</p>'
    )
    sections_html = "".join(
        _render_section(section, index, assets) for index, section in enumerate(content.sections)
    )
    reviews = _review_items(content)
    review_html = "".join(
        f'<li class="quick-card"><h3>{_render_safe_markdown(item.title, inline_only=True)}</h3>'
        f"<p>{_render_safe_markdown(item.text, inline_only=True)}</p></li>"
        for item in reviews
    )
    generated = html.escape(content.meta.generated_at)
    safe_katex_js = re.sub(r"</script", r"<\/script", katex_js, flags=re.IGNORECASE)
    safe_site_js = re.sub(r"</script", r"<\/script", site_js, flags=re.IGNORECASE)
    safe_katex_css = re.sub(r"</style", r"<\/style", katex_css, flags=re.IGNORECASE)
    safe_site_css = re.sub(r"</style", r"<\/style", site_css, flags=re.IGNORECASE)

    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">\n'
        f"<title>{title} · 学脉通学习网页</title>\n"
        f"<style>{safe_katex_css}</style>\n"
        f"<style>{safe_site_css}</style>\n"
        "</head>\n<body>\n"
        '<a class="skip-link" href="#main-content">跳到正文</a>\n'
        '<div class="sheet">\n'
        '<header class="hero">\n'
        '<p class="hero-kicker">学脉通 · 自足式学习网页</p>\n'
        f"<h1>{_render_safe_markdown(content.title, inline_only=True)}</h1>\n"
        f'<p class="hero-subtitle">{_render_safe_markdown(content.subtitle, inline_only=True)}</p>\n'
        '<div class="hero-meta">'
        f'<span class="chip">{len(content.sections)} 个章节</span>'
        f'<span class="chip">{knowledge_count} 个知识块</span>'
        f'<span class="chip">{question_count} 道原题</span>'
        f'<span class="chip">约 {reading_minutes} 分钟</span>'
        "</div>\n"
        f'<div class="notice"><span class="notice-mark">提示</span><span><strong>{notice}</strong>'
        "　讲解与预生成解答均由 AI 重新组织，公式、条件与结论请对照原资料核对。</span></div>\n"
        f"{source_line}\n"
        '<div class="flow-steps" aria-label="推荐学习顺序">'
        '<div class="flow-step"><span class="step-no">01 / 先问为什么</span><strong>它在解决什么问题</strong>'
        "<span>先读每个知识点的“先想一个问题”，带着疑问进入讲解。</span></div>"
        '<div class="flow-step is-focus"><span class="step-no">02 / 读懂讲解</span><strong>再看定义、步骤与例子</strong>'
        "<span>边读边核对条件与公式；关键结论和易错提醒帮你收束。</span></div>"
        '<div class="flow-step"><span class="step-no">03 / 学完就练</span><strong>做紧邻原资料的题</strong>'
        "<span>题目按原位置排列；先自己作答，再展开 AI 解答核对。</span></div>"
        "</div>\n</header>\n"
        '<div class="layout">\n'
        '<aside class="toc-aside" aria-label="章节目录">'
        '<p class="toc-title">本章目录 / Chapters</p>'
        f"{toc}"
        f"{toc_foot}"
        "</aside>\n"
        '<main class="content" id="main-content">\n'
        f'<details class="toc-mobile"><summary>章节导航（{len(content.sections)} 章）</summary>{toc}</details>\n'
        f"{sections_html}\n"
        '<section class="quick-review" id="quick-review" aria-label="考前速查卡">'
        '<div class="quick-review-head"><h2>考前速查卡</h2><span>只记最关键的条件与易错点</span></div>'
        f'<ul class="quick-grid">{review_html}</ul></section>\n'
        '<footer class="page-footer">'
        f"<p><strong>{notice}</strong>　本页由学脉通根据原资料重新组织，只供学习参考。</p>"
        f"<p>生成于 {generated} · 流程版本 {html.escape(content.meta.pipeline_version)} · "
        f"{html.escape(content.meta.generator_model)}</p>"
        "<p>所有样式、字体、图片与公式渲染资源均已内嵌，可离线打开；公式渲染使用 KaTeX（MIT License）。</p>"
        "</footer>\n</main>\n</div>\n</div>\n"
        f"<script>{safe_katex_js}</script>\n"
        f"<script>{safe_site_js}</script>\n"
        "</body>\n</html>\n"
    )


__all__ = ["PAGE_CSP", "render_site_html"]
