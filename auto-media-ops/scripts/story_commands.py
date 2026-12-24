"""Owner DM commands shared with the older inspiration collector."""
import re

# Keep the command anchored. A sentence mentioning 选题, or 调整选题, is not a new topic.
TOPIC_PREFIX = re.compile(r"^选题(?:\s*[:：]|\s+|$)")
SPARK = re.compile(r"^(?:灵感|想法|故事|点播|spark)\s*[:：]\s*(.+)$", re.I | re.S)

# Never echo unrecognized messages, attachments, or user-supplied markup.
HINTS = {
    "unknown": ("未识别这条指令", "想策划故事，可以发「选题：适合双旦的经典故事」或直接发《书名》。\n"
                "只想记录灵感，可以发「灵感：你的想法」。"),
    "topic": ("还需要选题内容", "请在「选题：」后写下题材或要求，正文最多 600 字。\n"
              "例如「选题：适合双旦、家喻户晓的故事」。"),
    "long": ("指令太长", "请把正文精简到 600 字以内，再发一次。"),
    "adjust": ("调整意见未提交", "请在想改的选题卡上点「调整选题」，填写意见后点「提交调整」。\n"
               "如果卡片已过期，可重新发送「选题：故事方向」。"),
    "revision": ("修改意见未提交", "请在收片七天内打开对应集的审看卡，点「提修改」并提交具体意见。"),
    "control": ("请在原卡操作", "请在对应卡片上点「确认制作」「暂停制作」或「取消制作」。"
                "取消开工前的选题请点「取消选题」。"),
    "help": ("飞书选题与制作", "发「选题：故事方向」、直接发《书名》或发「出片：本期要求」即可策划。\n"
             "调整、换题和确认请在选题卡操作。成片返修请在审看卡点「提修改」。"),
}


def hint_for(text):
    if text.lower() in {"帮助", "指令", "使用说明", "help", "/help", "菜单"}:
        return "help"
    if text in {"确认制作", "开始制作", "暂停制作", "取消制作", "恢复制作", "继续制作", "取消选题",
                "确认", "同意", "通过", "取消", "换一个", "暂存"}:
        return "control"
    if len(text) > 600:
        return "long"
    if text.startswith(("调整选题", "改选题")):
        return "adjust"
    if text.startswith(("修改", "提修改", "返修")):
        return "revision"
    if text.startswith(("选题", "出片", "制作", "做一期", "拍一期", "《")):
        return "topic"
    return "unknown"
