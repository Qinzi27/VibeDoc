# -*- coding: utf-8 -*-
"""
VibeDoc 多语言注册中心 (Centralized Language Specification Registry)

作为项目扫描 (`core/project.py`) 与文档解析/分块/流程图生成 (`core/parser.py`) 的单一数据源，
采用声明式配置驱动多语言适配，保持零第三方依赖。
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple


@dataclass(frozen=True)
class LanguageSpec:
    """单个语言/文件格式的声明式规范。"""

    id: str
    label: str
    tag: str  # 流程图与徽章短标识 (如 PY / JS / TS / HTML / CSS / GO / RS)
    icon: str
    extensions: Tuple[str, ...]
    category: str  # "doc" | "config" | "code" | "markup" | "style"
    splitter: str  # "txt" | "markdown" | "python" | "js" | "shell" | "html" | "css" | "brace" | "r" | "sql" | "end_block" | "none"
    comment_line: str = "#"
    comment_block: Optional[Tuple[str, str]] = None
    decorator_prefixes: Tuple[str, ...] = ()
    header_patterns: Tuple[str, ...] = ()
    decl_patterns: Tuple[str, ...] = ()
    class_scoped: bool = False
    end_block_openers: Tuple[str, ...] = ()
    project_markers: Tuple[str, ...] = ()
    project_type: str = ""
    project_badge_zh: str = ""
    project_badge_en: str = ""
    project_summary_zh: str = ""
    project_summary_en: str = ""

    def to_public_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "label": self.label,
            "tag": self.tag,
            "icon": self.icon,
            "category": self.category,
            "splitter": self.splitter,
            "comment_line": self.comment_line,
            "comment_block": list(self.comment_block) if self.comment_block else None,
        }


# =============================================================================
# 语言规范注册表 (按档位清晰组织)
# =============================================================================
LANGUAGE_SPECS: List[LanguageSpec] = [
    # ---- 核心文档与配置格式 ----
    LanguageSpec(
        id="txt",
        label="Plain Text",
        tag="TXT",
        icon="📄",
        extensions=(".txt",),
        category="doc",
        splitter="txt",
        comment_line="#",
    ),
    LanguageSpec(
        id="markdown",
        label="Markdown",
        tag="MD",
        icon="📝",
        extensions=(".md", ".markdown", ".mdx", ".mdc"),
        category="doc",
        splitter="markdown",
        comment_line="",
        comment_block=("<!--", "-->"),
    ),
    LanguageSpec(
        id="json",
        label="JSON",
        tag="JSON",
        icon="⚙️",
        extensions=(".json",),
        category="config",
        splitter="none",
        comment_line="//",
    ),
    LanguageSpec(
        id="yaml",
        label="YAML",
        tag="YAML",
        icon="⚙️",
        extensions=(".yaml", ".yml"),
        category="config",
        splitter="none",
        comment_line="#",
    ),
    LanguageSpec(
        id="toml",
        label="TOML",
        tag="TOML",
        icon="⚙️",
        extensions=(".toml",),
        category="config",
        splitter="none",
        comment_line="#",
    ),
    LanguageSpec(
        id="csv",
        label="CSV Table",
        tag="CSV",
        icon="📊",
        extensions=(".csv",),
        category="config",
        splitter="none",
        comment_line="#",
    ),
    LanguageSpec(
        id="tsv",
        label="TSV Table",
        tag="TSV",
        icon="📊",
        extensions=(".tsv",),
        category="config",
        splitter="none",
        comment_line="#",
    ),
    LanguageSpec(
        id="conf",
        label="Server Config / Nginx / INI",
        tag="CONF",
        icon="⚙️",
        extensions=(".conf", ".ini", ".env"),
        category="config",
        splitter="none",
        comment_line="#",
    ),
    # ---- 原生内置代码语言 ----
    LanguageSpec(
        id="python",
        label="Python",
        tag="PY",
        icon="🐍",
        extensions=(".py",),
        category="code",
        splitter="python",
        comment_line="#",
        decorator_prefixes=("@",),
        project_markers=("pyproject.toml", "requirements.txt"),
        project_type="python_project",
        project_badge_zh="Python 项目",
        project_badge_en="Python Project",
        project_summary_zh="Python 源码与脚本工程",
        project_summary_en="Python module and script project",
    ),
    LanguageSpec(
        id="javascript",
        label="JavaScript",
        tag="JS",
        icon="⚡",
        extensions=(".js", ".mjs"),
        category="code",
        splitter="js",
        comment_line="//",
        comment_block=("/*", "*/"),
        project_markers=("package.json",),
        project_type="js_node_project",
        project_badge_zh="JavaScript / Node 项目",
        project_badge_en="JS / Node Project",
        project_summary_zh="前端或 Node.js 模块工程",
        project_summary_en="JavaScript / ES Module project",
    ),
    LanguageSpec(
        id="commonjs",
        label="CommonJS",
        tag="CJS",
        icon="📦",
        extensions=(".cjs",),
        category="code",
        splitter="js",
        comment_line="//",
        comment_block=("/*", "*/"),
        project_markers=("package.json",),
        project_type="js_node_project",
        project_badge_zh="JavaScript / Node 项目",
        project_badge_en="JS / Node Project",
        project_summary_zh="Node.js CommonJS 模块工程",
        project_summary_en="Node.js CommonJS module project",
    ),
    LanguageSpec(
        id="shell",
        label="Shell",
        tag="SH",
        icon="🐚",
        extensions=(".sh", ".bash", ".zsh"),
        category="code",
        splitter="shell",
        comment_line="#",
    ),
    # ---- 第一档：TypeScript / TSX / JSX、HTML、CSS ----
    LanguageSpec(
        id="typescript",
        label="TypeScript",
        tag="TS",
        icon="🔷",
        extensions=(".ts", ".mts", ".cts"),
        category="code",
        splitter="js",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("@",),
        project_markers=("tsconfig.json",),
        project_type="ts_project",
        project_badge_zh="TypeScript 项目",
        project_badge_en="TypeScript Project",
        project_summary_zh="TypeScript 类型化前端或 Node 工程",
        project_summary_en="Typed TypeScript application or library",
    ),
    LanguageSpec(
        id="tsx",
        label="TSX / React",
        tag="TSX",
        icon="⚛️",
        extensions=(".tsx",),
        category="code",
        splitter="js",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("@",),
        project_type="ts_project",
        project_badge_zh="TypeScript / React 项目",
        project_badge_en="TypeScript / React Project",
        project_summary_zh="React + TypeScript 组件化前端工程",
        project_summary_en="React + TypeScript component project",
    ),
    LanguageSpec(
        id="jsx",
        label="JSX / React",
        tag="JSX",
        icon="⚛️",
        extensions=(".jsx",),
        category="code",
        splitter="js",
        comment_line="//",
        comment_block=("/*", "*/"),
        project_type="js_node_project",
        project_badge_zh="React / JSX 项目",
        project_badge_en="React / JSX Project",
        project_summary_zh="React JSX 前端组件工程",
        project_summary_en="React JSX component project",
    ),
    LanguageSpec(
        id="html",
        label="HTML",
        tag="HTML",
        icon="🌐",
        extensions=(".html", ".htm"),
        category="markup",
        splitter="html",
        comment_line="",
        comment_block=("<!--", "-->"),
        project_type="web_project",
        project_badge_zh="Web 前端项目",
        project_badge_en="Web Frontend Project",
        project_summary_zh="HTML / CSS / 脚本构成的 Web 页面工程",
        project_summary_en="Web pages and frontend stylesheets project",
    ),
    LanguageSpec(
        id="css",
        label="CSS / Stylesheet",
        tag="CSS",
        icon="🎨",
        extensions=(".css", ".scss", ".less"),
        category="style",
        splitter="css",
        comment_line="//",
        comment_block=("/*", "*/"),
        project_type="web_project",
        project_badge_zh="Web 样式与前端项目",
        project_badge_en="Web & Stylesheet Project",
        project_summary_zh="CSS / SCSS 样式表与界面工程",
        project_summary_en="CSS / SCSS stylesheet project",
    ),
    LanguageSpec(
        id="vue",
        label="Vue SFC",
        tag="VUE",
        icon="💚",
        extensions=(".vue",),
        category="markup",
        splitter="html",
        comment_line="",
        comment_block=("<!--", "-->"),
        project_markers=("nuxt.config.ts", "nuxt.config.js", "vue.config.js"),
        project_type="web_project",
        project_badge_zh="Vue 前端项目",
        project_badge_en="Vue Frontend Project",
        project_summary_zh="Vue 单文件组件 (.vue) 前端工程",
        project_summary_en="Vue Single-File Component (.vue) frontend project",
    ),
    LanguageSpec(
        id="svelte",
        label="Svelte",
        tag="SVELTE",
        icon="🧡",
        extensions=(".svelte",),
        category="markup",
        splitter="html",
        comment_line="",
        comment_block=("<!--", "-->"),
        project_markers=("svelte.config.js", "svelte.config.ts"),
        project_type="web_project",
        project_badge_zh="Svelte 前端项目",
        project_badge_en="Svelte Frontend Project",
        project_summary_zh="Svelte 组件化前端工程",
        project_summary_en="Svelte component frontend project",
    ),
    LanguageSpec(
        id="xml",
        label="XML / SVG",
        tag="XML",
        icon="🧩",
        extensions=(".xml", ".svg"),
        category="markup",
        splitter="html",
        comment_line="",
        comment_block=("<!--", "-->"),
    ),
    LanguageSpec(
        id="php",
        label="PHP",
        tag="PHP",
        icon="🐘",
        extensions=(".php", ".phtml"),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        class_scoped=True,
        header_patterns=(
            r"^<\?php\b",
            r"^declare\s*\(",
            r"^namespace\b",
            r"^use\b",
            r"^(?:require|include)(?:_once)?\b",
        ),
        decl_patterns=(
            r"^(?:(?:final|abstract|readonly)\s+)*(?:class|interface|trait|enum)\s+[A-Za-z_]\w*",
            r"^(?:(?:public|protected|private|static|final|abstract)\s+)*function\s+&?[A-Za-z_]\w*\s*\(",
        ),
        project_markers=("composer.json",),
        project_type="php_project",
        project_badge_zh="PHP Web 项目",
        project_badge_en="PHP Web Project",
        project_summary_zh="PHP 服务端与动态网页工程",
        project_summary_en="PHP server-side web application project",
    ),
    # ---- 第二档：通用花括号语言家族（Go / Rust / C / C++ / Java / C# / Swift / Kotlin） ----
    LanguageSpec(
        id="go",
        label="Go",
        tag="GO",
        icon="🐹",
        extensions=(".go",),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        header_patterns=(r"^package\b", r"^import\b"),
        decl_patterns=(
            r"^func\b",
            r"^type\b",
            r"^const\s*\(",
            r"^var\s*\(",
        ),
        project_markers=("go.mod",),
        project_type="go_project",
        project_badge_zh="Go 项目",
        project_badge_en="Go Project",
        project_summary_zh="Go 语言服务端或命令行工程",
        project_summary_en="Go module and service project",
    ),
    LanguageSpec(
        id="rust",
        label="Rust",
        tag="RS",
        icon="🦀",
        extensions=(".rs",),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("#[",),
        header_patterns=(
            r"^#!\[",
            r"^use\b",
            r"^pub(?:\([^)]*\))?\s+use\b",
            r"^extern\s+crate\b",
            r"^(?:pub(?:\([^)]*\))?\s+)?mod\s+[a-zA-Z_]\w*\s*;",
        ),
        decl_patterns=(
            r"^(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?(?:extern\s+\"[^\"]+\"\s+)?(?:fn|struct|enum|trait|impl|type|mod|static|const)\b",
            r"^macro_rules!\s+[a-zA-Z_]\w*",
        ),
        project_markers=("Cargo.toml",),
        project_type="rust_project",
        project_badge_zh="Rust 项目",
        project_badge_en="Rust Project",
        project_summary_zh="Rust Cargo 系统与高性能工程",
        project_summary_en="Rust Cargo crate and systems project",
    ),
    LanguageSpec(
        id="c",
        label="C",
        tag="C",
        icon="⚙️",
        extensions=(".c", ".h"),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        header_patterns=(
            r"^#\s*include\b",
            r"^#\s*pragma\b",
            r"^#\s*(?:ifndef|ifdef|define)\b",
        ),
        decl_patterns=(
            r"^(?:typedef\s+)?(?:struct|enum|union)\b",
        ),
        project_type="c_cpp_project",
        project_badge_zh="C / C++ 项目",
        project_badge_en="C / C++ Project",
        project_summary_zh="C / C++ 系统与底层源码工程",
        project_summary_en="C / C++ systems and native project",
    ),
    LanguageSpec(
        id="cpp",
        label="C++",
        tag="CPP",
        icon="⚙️",
        extensions=(".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("template", "[["),
        header_patterns=(
            r"^#\s*include\b",
            r"^#\s*pragma\b",
            r"^#\s*(?:ifndef|ifdef|define)\b",
            r"^using\s+(?:namespace\s+)?[a-zA-Z_]",
        ),
        decl_patterns=(
            r"^template\s*<",
            r"^namespace\b",
            r"^(?:class|struct|enum|union|typedef|concept)\b",
        ),
        project_markers=("CMakeLists.txt",),
        project_type="c_cpp_project",
        project_badge_zh="C / C++ 项目",
        project_badge_en="C / C++ Project",
        project_summary_zh="C / C++ 系统与高性能原生工程",
        project_summary_en="C / C++ native application or library",
    ),
    LanguageSpec(
        id="java",
        label="Java",
        tag="JAVA",
        icon="☕",
        extensions=(".java",),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("@",),
        class_scoped=True,
        header_patterns=(r"^package\b", r"^import\b"),
        decl_patterns=(
            r"^(?:(?:public|protected|private|abstract|final|static|sealed|non-sealed|strictfp)\s+)*(?:class|interface|enum|record|@interface)\b",
        ),
        project_markers=("pom.xml", "build.gradle", "build.gradle.kts"),
        project_type="java_project",
        project_badge_zh="Java 项目",
        project_badge_en="Java Project",
        project_summary_zh="Java / JVM 工程与服务源码",
        project_summary_en="Java / JVM project",
    ),
    LanguageSpec(
        id="cs",
        label="C#",
        tag="CS",
        icon="🔷",
        extensions=(".cs",),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("[",),
        class_scoped=True,
        header_patterns=(
            r"^(?:global\s+)?using\b",
            r"^namespace\s+[a-zA-Z0-9_.]+\s*;",
        ),
        decl_patterns=(
            r"^(?:(?:public|private|protected|internal|static|abstract|sealed|partial|readonly|ref|unsafe|file)\s+)*(?:namespace|class|struct|interface|record|enum|delegate)\b",
        ),
        project_markers=("*.csproj", "*.sln"),
        project_type="csharp_project",
        project_badge_zh="C# / .NET 项目",
        project_badge_en="C# / .NET Project",
        project_summary_zh="C# / .NET 应用与类库工程",
        project_summary_en="C# / .NET application or library",
    ),
    LanguageSpec(
        id="swift",
        label="Swift",
        tag="SWIFT",
        icon="🦅",
        extensions=(".swift",),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("@",),
        class_scoped=True,
        header_patterns=(r"^(?:@_exported\s+)?import\b",),
        decl_patterns=(
            r"^(?:(?:public|private|fileprivate|internal|open|final|indirect|nonisolated|static|class|override|mutating|nonmutating|convenience|required|async)\s+)*(?:class|struct|enum|protocol|extension|actor|func|init|deinit|typealias)\b",
        ),
        project_markers=("Package.swift",),
        project_type="swift_project",
        project_badge_zh="Swift 项目",
        project_badge_en="Swift Project",
        project_summary_zh="Swift / Apple 生态应用与 Package 工程",
        project_summary_en="Swift package or Apple platform project",
    ),
    LanguageSpec(
        id="kotlin",
        label="Kotlin",
        tag="KT",
        icon="🟣",
        extensions=(".kt", ".kts"),
        category="code",
        splitter="brace",
        comment_line="//",
        comment_block=("/*", "*/"),
        decorator_prefixes=("@",),
        class_scoped=True,
        header_patterns=(r"^package\b", r"^import\b"),
        decl_patterns=(
            r"^(?:(?:public|private|protected|internal|open|abstract|sealed|data|enum|annotation|value|inline|noinline|crossinline|suspend|override|operator|infix|tailrec|external|companion|actual|expect)\s+)*(?:class|interface|object|fun|typealias)\b",
        ),
        project_type="kotlin_project",
        project_badge_zh="Kotlin 项目",
        project_badge_en="Kotlin Project",
        project_summary_zh="Kotlin / Android 或 JVM 工程",
        project_summary_en="Kotlin / JVM or Android project",
    ),
    # ---- 第三档：数据科学、查询与脚本语言（R / SQL / Julia / Lua / Ruby） ----
    LanguageSpec(
        id="r",
        label="R",
        tag="R",
        icon="📊",
        extensions=(".r",),
        category="code",
        splitter="r",
        comment_line="#",
        header_patterns=(
            r"^(?:suppressPackageStartupMessages\s*\(\s*)?(?:library|require|source|options)\s*\(",
        ),
        decl_patterns=(
            r"^[a-zA-Z_.][a-zA-Z0-9_.]*\s*(?:<-|=)\s*function\s*\(",
            r"^[a-zA-Z_.][a-zA-Z0-9_.]*\s*(?:<-|=)\s*R6::R6Class\s*\(",
            r"^setClass\s*\(",
        ),
        project_markers=("DESCRIPTION", "*.Rproj"),
        project_type="r_project",
        project_badge_zh="R 数据分析项目",
        project_badge_en="R Analytics Project",
        project_summary_zh="R 统计建模、绘图与数据分析脚本工程",
        project_summary_en="R statistical computing and data analysis project",
    ),
    LanguageSpec(
        id="sql",
        label="SQL",
        tag="SQL",
        icon="🗄️",
        extensions=(".sql",),
        category="code",
        splitter="sql",
        comment_line="--",
        comment_block=("/*", "*/"),
        project_type="sql_project",
        project_badge_zh="SQL 数据库项目",
        project_badge_en="SQL Database Project",
        project_summary_zh="SQL Schema、视图与数据查询脚本集合",
        project_summary_en="SQL schemas, views, and analytics queries",
    ),
    LanguageSpec(
        id="julia",
        label="Julia",
        tag="JL",
        icon="🔬",
        extensions=(".jl",),
        category="code",
        splitter="end_block",
        comment_line="#",
        comment_block=("#=", "=#"),
        header_patterns=(
            r"^using\b",
            r"^import\b",
            r"^include\s*\(",
        ),
        decl_patterns=(
            r"^(?:function|macro|module|baremodule|struct|mutable\s+struct|abstract\s+type|primitive\s+type)\b",
            r"^[a-zA-Z_]\w*(?:\{[^}]*\})?\s*\([^)]*\)\s*=",
        ),
        project_markers=("Project.toml",),
        project_type="julia_project",
        project_badge_zh="Julia 科学计算项目",
        project_badge_en="Julia Scientific Project",
        project_summary_zh="Julia 数值计算与科研建模工程",
        project_summary_en="Julia scientific computing project",
    ),
    LanguageSpec(
        id="lua",
        label="Lua",
        tag="LUA",
        icon="🌙",
        extensions=(".lua",),
        category="code",
        splitter="end_block",
        comment_line="--",
        comment_block=("--[[", "]]"),
        header_patterns=(
            r"^(?:local\s+[a-zA-Z_]\w*\s*=\s*)?require\s*[\(\"']",
        ),
        decl_patterns=(
            r"^(?:local\s+)?function\s+[a-zA-Z_][a-zA-Z0-9_.:]*\s*\(",
            r"^(?:local\s+)?[a-zA-Z_][a-zA-Z0-9_.]*\s*=\s*function\s*\(",
        ),
        project_type="lua_project",
        project_badge_zh="Lua 脚本项目",
        project_badge_en="Lua Script Project",
        project_summary_zh="Lua 嵌入式脚本与插件工程",
        project_summary_en="Lua scripting and plugin project",
    ),
    LanguageSpec(
        id="ruby",
        label="Ruby",
        tag="RB",
        icon="💎",
        extensions=(".rb",),
        category="code",
        splitter="end_block",
        comment_line="#",
        comment_block=("=begin", "=end"),
        class_scoped=True,
        header_patterns=(
            r"^require(?:_relative)?\b",
            r"^autoload\b",
        ),
        decl_patterns=(
            r"^(?:module|class|def)\b",
        ),
        project_markers=("Gemfile",),
        project_type="ruby_project",
        project_badge_zh="Ruby 项目",
        project_badge_en="Ruby Project",
        project_summary_zh="Ruby 应用与脚本工程",
        project_summary_en="Ruby application and script project",
    ),
]


EXT_TO_SPEC: Dict[str, LanguageSpec] = {}
ID_TO_SPEC: Dict[str, LanguageSpec] = {}


def _rebuild_indices() -> None:
    EXT_TO_SPEC.clear()
    ID_TO_SPEC.clear()
    for spec in LANGUAGE_SPECS:
        ID_TO_SPEC[spec.id] = spec
        for ext in spec.extensions:
            EXT_TO_SPEC[ext.lower()] = spec


_rebuild_indices()


def get_language_by_filename(filename: str) -> Optional[LanguageSpec]:
    """根据文件名后缀查找对应的语言规范。"""
    low = (filename or "").strip().lower()
    dot_idx = low.rfind(".")
    if dot_idx == -1:
        return None
    return EXT_TO_SPEC.get(low[dot_idx:])


def get_language_by_id(lang_id: str) -> Optional[LanguageSpec]:
    return ID_TO_SPEC.get((lang_id or "").strip().lower())


def get_supported_extensions() -> Set[str]:
    return set(EXT_TO_SPEC.keys())


def get_code_extensions() -> Set[str]:
    return {
        ext
        for ext, spec in EXT_TO_SPEC.items()
        if spec.category in ("code", "markup", "style")
    }


def get_doc_extensions() -> Set[str]:
    return {
        ext
        for ext, spec in EXT_TO_SPEC.items()
        if spec.category == "doc"
    }
