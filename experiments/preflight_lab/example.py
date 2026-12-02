"""离线演示的显式区块样本；explicit-block fixture for the offline demo."""

# @AI:CONSTRAINT deps
# FORBID_IMPORT: requests, torch
# @AI:END

# @AI:LOCK normalize
def normalize(values):
    """把数值转换成浮点列表；convert numeric values into a list of floats."""
    return [float(value) for value in values]
# @AI:END

# @AI:EDIT score
def score(values):
    """计算非空数值列表的得分；calculate a score for a nonempty numeric list."""
    return sum(values)
# @AI:END
