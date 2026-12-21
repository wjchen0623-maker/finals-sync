"""Opt-in local review of visible study messages. Does not write files or the ledger."""
import argparse
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import sys


def visible_text(parts):
    if isinstance(parts, str):
        return parts.strip()
    chunks = []
    for part in parts:
        kind = part.get("type", "").lower()
        if kind in {"text", "input_text", "output_text"}:
            chunks.append(part["text"])
        elif "image" in kind:
            chunks.append("[附图请回原会话核对]")
    return "\n".join(chunks).strip()


def codex_events(stream, wanted):
    # Some clients emit the same turn as an event and a completed item.
    seen = set()
    previous = None
    for line in stream:
        row = json.loads(line)
        if row.get("type") != "event_msg":
            continue
        event = row["payload"]
        kind = event.get("type")
        if kind == "item_completed":
            item = event["item"]
            role = {"UserMessage": "本人", "AgentMessage": "助手"}.get(item.get("type"))
            if not role:
                continue
            ident = item.get("id")
            if ident and ident in seen:
                continue
            if ident:
                seen.add(ident)
            text = visible_text(item.get("content", []))
        elif kind in ("user_message", "agent_message"):
            role = "本人" if kind == "user_message" else "助手"
            text = visible_text(event.get("message", ""))
        else:
            continue
        stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone()
        identity = (role, text, stamp.replace(microsecond=0))
        if previous and previous[0] == identity and previous[1] != kind:
            previous = None
            continue
        previous = (identity, kind)
        if stamp.date() == wanted:
            yield stamp, role, text


def harness_events(stream, wanted):
    for line in stream:
        row = json.loads(line)
        role = {"user/message": "本人", "assistant/message": "助手"}.get(row.get("type"))
        if not role:
            continue
        stamp = datetime.fromtimestamp(row["time"]/1000)
        if stamp.date() != wanted:
            continue
        data = row["data"]
        if role == "助手":
            data = data["message"]
        yield stamp, role, visible_text(data["content"])


def messages(path, args, opener):
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        header = json.loads(next(stream))
        if args.format == "codex":
            if header.get("type") != "session_meta":
                raise ValueError("未知格式")
            header = header["payload"]
            source = header.get("source")
            if isinstance(source, dict) and "subagent" in source:
                return
            parser = codex_events
        else:
            parser = harness_events
        cwd = Path(header["cwd"])
        if not cwd.is_absolute() or not any(cwd.resolve().is_relative_to(root) for root in args.workspace):
            return
        automated = False
        for stamp, role, text in parser(stream, args.day):
            if not text:
                continue
            if role == "本人":
                automated = text.startswith(("<heartbeat", "<automation", "Automation:", "自动化任务："))
            if automated or text.startswith(("<heartbeat", "<automation", "<system-reminder>",
                                            "<environment_context>", "Time sampled while preparing turn")):
                continue
            yield stamp.strftime("%H:%M:%S"), role, text


def show(turns, first, offset):
    budget = 4000
    if first > len(turns) or offset >= len(turns[first-1][2]):
        raise ValueError("起始序号或偏移超出范围")
    for index in range(first-1, len(turns)):
        stamp, role, text = turns[index]
        if not budget:
            print("续读 --first", index+1)
            return
        part = text[offset:offset+budget]
        print(index+1, stamp, role, part)
        if len(part)+offset < len(text):
            print("续读 --first", index+1, "--offset", offset+len(part))
            return
        budget -= len(part)
        offset = 0
    print("到达当日末尾")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--format", choices=("codex", "harness"), required=True)
    parser.add_argument("--sessions", type=Path, required=True, help="会话目录")
    parser.add_argument("--workspace", type=Path, action="append", required=True, help="允许的学习目录，可重复")
    parser.add_argument("--session", help="索引中的编号。省略时只显示索引")
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    if args.first < 1 or args.offset < 0:
        parser.error("序号从 1 起，偏移从 0 起")
    if any(not p.is_dir() or not p.is_absolute() or p.resolve().parent == p.resolve()
           for p in [args.sessions, *args.workspace]):
        parser.error("请显式提供已存在的绝对目录，不接受整个盘符")
    root = args.sessions.resolve()
    args.workspace = [p.resolve() for p in args.workspace]
    pattern = "rollout-*.jsonl"
    opener = open
    errors_to_report = (OSError, StopIteration, KeyError, ValueError, TypeError,
                        AttributeError, EOFError, OverflowError, RuntimeError)
    if args.format == "harness":
        try:
            from compression import zstd
        except ImportError:
            parser.error("压缩记录需 Python 3.14+ 的 compression.zstd")
        pattern, opener = "session.v4.jsonl.zstd", zstd.open
        errors_to_report += (zstd.ZstdError,)
    count = errors = 0
    for path in sorted(root.rglob(pattern)):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        sid = hashlib.sha256(path.relative_to(root).as_posix().encode()).hexdigest()[:16]
        if args.session and args.session != sid:
            continue
        try:
            turns = list(messages(path, args, opener))
            if not turns:
                continue
            count += 1
            print(sid, turns[0][0], turns[-1][0], len(turns), "条，本人消息", sum(t[1]=="本人" for t in turns))
            if args.session:
                show(turns, args.first, args.offset)
        except errors_to_report as exc:
            errors += 1
            print("读取缺口", sid, type(exc).__name__, file=sys.stderr)
    print("匹配会话", count, "读取缺口", errors, "· 本机日期。消息数量不代表学习进度。")
    return int(errors > 0 or (args.session is not None and not count))


if __name__ == "__main__":
    sys.exit(main())
