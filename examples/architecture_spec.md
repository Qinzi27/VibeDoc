# 中间态 Vibe Coding 架构说明书 (.md 视图示例)

打开就是纯文本，**不丢失任何信息**；同时标题、列表、表格与 `@AI:*` 语义方块一目了然，方便阅读其他开发者的 AI 协作写法。

## 1. 核心协议标签对照表

| 标签 | 含义 | AI 行为 | 编辑器默认渲染方式 |
| :--- | :--- | :--- | :--- |
| `@AI:LOCK` | 保护区域 | 不允许修改 | **折叠实现**：仅渲染函数名与作用注释，点击可弹窗查看 |
| `@AI:EDIT` | 修改目标 | 优先检查并修改 | **焦点展开**：高亮显示待修改区域，点击可弹窗精修 |
| `@AI:SKIP` | 无关注释 | 可以忽略其内容 | **弱化折叠**：置灰收起，发送给 AI 时可自动剥离 |
| `@AI:CONSTRAINT` | 关键约束 | 必须阅读并遵守 | **规则卡片**：醒目展示架构红线并注入顶层 Prompt |
| `@AI:CONTEXT` | 背景说明 | 需要时阅读 | **背景卡片**：展示模块上下文说明 |

## 2. 核心代码模块与 AI 边界定义

# @AI:CONTEXT
# 推理层采用二段式设计：底层初始化由资深开发者锁定 (@AI:LOCK)，上层提示词编排交由 AI 迭代 (@AI:EDIT)。

# @AI:CONSTRAINT
# 严禁使用 requests 库发起外部网络请求，所有推理必须在本地离线完成 (FORBID: requests, urllib3)。

```python
# @AI:LOCK
def load_model():
    # Stable implementation; preserve this function.
    return initialize_mlx()

# @AI:EDIT
def format_chat_template(system_msg: str, user_msg: str) -> str:
    # 将系统提示词与用户输入拼接为标准对话模板，请补充空字符串校验
    return f"<|system|>\n{system_msg}\n<|user|>\n{user_msg}\n<|assistant|>\n"
```

## 3. 开发者个人草稿区

# @AI:SKIP
# 这里记录一些头脑风暴草稿：比如未来是否支持 WebGPU？
# AI 看到 @AI:SKIP 标签应当直接跳过，不要把这段话当成需求去实现。
