# 哪一步变慢了？ · Timing review

这份模拟报告对比两次构建。点击上方的「任务」或「表格」打开筛选后的大纲。点左侧行号可以核对原文。

## 耗时对比 · Before and after

点 **探索表格 → 条形图**，把数值列切换到 **变化 ms**。向右的条形表示耗时增加，向左表示节省时间。点任意条形可定位该行。

| 步骤 Step | 原版 ms | 新版 ms | 变化 ms |
| :--- | ---: | ---: | ---: |
| 读取文件 · Read | 84 | 56 | -28 |
| 解析文档 · Parse | 120 | 90 | -30 |
| 建立索引 · Index | 40 | 62 | 22 |
| 绘制页面 · Render | 75 | 75 | 0 |
| 导出 · Export | 45 | — | — |

[打开 CSV 数据](timing.csv) 可以单独查看记录。导出步骤缺少新版测量值，比较时先把这一项单独列出。

## 核对清单 · Checklist

- [x] 确认时间单位为毫秒
- [ ] 找到耗时增加的步骤
- [ ] 区分没有变化与没有数据
- [ ] 对照源码中的计算方式

在正文或大纲中勾选任务，再按 **⌘S / Ctrl+S** 保存。再次点击同一项即可切换回原状态。

### 计算方式 · Calculation

```python
def difference(before, after):
    if before is None or after is None:
        return None
    return after - before
```

建立索引耗时从 40 ms 变为 62 ms，变化量为 62 − 40 = **+22 ms**。绘制页面两次都是 75 ms，变化量为 75 − 75 = **0 ms**。

## English walkthrough

Choose **Explore table → Bar chart** and select **变化 ms** for Values. Indexing took 22 ms longer. Rendering was unchanged. Export has no new measurement. Select a bar to inspect the row. Check tasks in Contents or in the document, then press **⌘S / Ctrl+S** to save.
