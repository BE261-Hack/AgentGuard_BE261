"""Module D — Rich 기반 실시간 TUI.

이벤트 큐에서 이벤트를 소비하며 마스킹 현황을 터미널에 표시.
"""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime
from typing import Any

from rich.columns import Columns
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from agentguard.events import consume

MAX_LOG = 30
MAX_PAIR = 3
PREVIEW_LEN = 240

_ICONS = {
    "request_start":    ("🟢", "bold green"),
    "detection":        ("🔍", "bold yellow"),
    "tokenize":         ("🔀", "bold cyan"),
    "tokenize_reuse":   ("♻️ ", "cyan"),
    "request_sent":     ("📤", "blue"),
    "response_received":("📥", "blue"),
    "restore":          ("🔄", "bold magenta"),
    "restore_fail":     ("⚠️ ", "bold red"),
    "request_done":     ("✅", "bold green"),
    "cache_hit":        ("⚡", "dim green"),
    "cache_miss":       ("❌", "dim red"),
    "server_tool_warning": ("🚨", "bold red"),
    "error":            ("💥", "bold red"),
}


def _fmt_event(kind: str, payload: dict) -> Text:
    icon, style = _ICONS.get(kind, ("·", "white"))
    t = Text()
    t.append(f"{icon} ", style=style)
    t.append(f"{kind:<22}", style=style)

    if kind == "request_start":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(payload.get("provider", ""), style="bold")
    elif kind == "detection":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(payload.get("type", ""), style="yellow")
        t.append(f"  ×{payload.get('count', 0)}", style="bold yellow")
    elif kind == "tokenize":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(payload.get("type", ""), style="cyan")
        t.append(f"  →  {payload.get('fake_preview', '')}…", style="dim cyan")
    elif kind == "request_sent":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(f"{payload.get('body_size', 0):,} bytes", style="blue")
    elif kind == "response_received":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(f"latency {payload.get('latency_ms', 0)}ms", style="blue")
    elif kind == "restore":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(f"{payload.get('count', 0)}개 복원", style="magenta")
    elif kind == "request_done":
        t.append(f"[{payload.get('request_id', '')}]  ", style="dim")
        t.append(f"총 {payload.get('total_ms', 0)}ms", style="green")
    elif kind == "server_tool_warning":
        sev = payload.get("severity", "")
        t.append(f"[{sev}] ", style="bold red" if sev == "critical" else "bold yellow")
        t.append(payload.get("message", "")[:60], style="red")
    elif kind == "error":
        t.append(payload.get("message", "")[:60], style="red")
    elif kind in ("cache_hit", "cache_miss"):
        t.append(f"[{payload.get('request_id', '')}]  hash={payload.get('hash', '')}", style="dim")

    return t


def _make_log_panel(log: deque) -> Panel:
    table = Table(box=None, show_header=False, padding=(0, 1), expand=True)
    table.add_column("time", style="dim", width=8, no_wrap=True)
    table.add_column("event", ratio=1)

    for ts, kind, payload in log:
        table.add_row(ts, _fmt_event(kind, payload))

    return Panel(table, title="[bold]이벤트 로그[/bold]", border_style="blue", padding=(0, 1))


def _make_pair_panel(pairs: deque) -> Panel:
    lines = Text()
    for direction, original, transformed in pairs:
        if direction == "outgoing":
            label_o, label_t = "[blue]요청 원본[/blue]", "[cyan]LLM 전송[/cyan]"
        else:
            label_o, label_t = "[magenta]응답 원본[/magenta]", "[green]복원 결과[/green]"
        lines.append_text(Text.from_markup(f"  {label_o}: "))
        lines.append(
            original[:PREVIEW_LEN] + ("…" if len(original) > PREVIEW_LEN else ""),
            style="dim",
        )
        lines.append("\n")
        lines.append_text(Text.from_markup(f"  {label_t}: "))
        lines.append(
            transformed[:PREVIEW_LEN] + ("…" if len(transformed) > PREVIEW_LEN else ""),
            style="bold",
        )
        lines.append("\n\n")
    return Panel(lines, title="[bold]치환/복원 미리보기[/bold]", border_style="cyan", padding=(0, 1))


def _make_stats_panel(stats: dict) -> Panel:
    t = Text(justify="center")
    t.append(f"요청 {stats['requests']}  ", style="bold green")
    t.append("│  ", style="dim")
    t.append(f"마스킹 {stats['masked']}  ", style="bold cyan")
    t.append("│  ", style="dim")
    t.append(f"복원 {stats['restored']}  ", style="bold magenta")
    t.append("│  ", style="dim")
    t.append(f"캐시 히트 {stats['cache_hits']}", style="bold yellow")
    return Panel(t, title="[bold]통계[/bold]", border_style="green")


async def run_tui(session_id: str, master: Any = None) -> None:
    console = Console()
    log: deque = deque(maxlen=MAX_LOG)
    pairs: deque = deque(maxlen=MAX_PAIR)
    stats = {"requests": 0, "masked": 0, "restored": 0, "cache_hits": 0}

    def make_layout() -> Layout:
        layout = Layout()
        layout.split_column(
            Layout(
                Panel(
                    Text.from_markup(
                        f"  🛡️  [bold white]AgentGuard[/bold white]  "
                        f"│  세션: [cyan]{session_id}[/cyan]  "
                        f"│  프록시: [green]localhost:8080[/green]  "
                        f"│  환경변수: [yellow]HTTPS_PROXY=http://localhost:8080[/yellow]"
                    ),
                    border_style="bright_blue",
                ),
                name="header",
                size=3,
            ),
            Layout(name="body"),
            Layout(_make_stats_panel(stats), name="footer", size=4),
        )
        layout["body"].split_row(
            Layout(_make_log_panel(log), name="log", ratio=2),
            Layout(_make_pair_panel(pairs), name="pair", ratio=3),
        )
        return layout

    with Live(make_layout(), console=console, refresh_per_second=4, screen=True) as live:
        try:
            while True:
                try:
                    event = await asyncio.wait_for(consume(), timeout=0.25)
                except asyncio.TimeoutError:
                    live.update(make_layout())
                    continue

                ts = datetime.now().strftime("%H:%M:%S")
                kind = event.kind
                payload = event.payload

                log.append((ts, kind, payload))

                if kind == "request_start":
                    stats["requests"] += 1
                elif kind == "tokenize":
                    stats["masked"] += 1
                elif kind == "restore":
                    stats["restored"] += payload.get("count", 0)
                elif kind == "cache_hit":
                    stats["cache_hits"] += 1
                elif kind == "text_pair":
                    pairs.append((
                        payload.get("direction", ""),
                        payload.get("original", ""),
                        payload.get("transformed", ""),
                    ))

                live.update(make_layout())

        except (asyncio.CancelledError, KeyboardInterrupt):
            pass
