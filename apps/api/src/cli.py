"""Typer CLI: `aivid generate "<topic>"`."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from .domain.models import AspectRatio, Language, TopicBrief
from .storage import JobStore
from .workflows import VideoGenerationWorkflow

app = typer.Typer(help="AI Video MVP CLI")
console = Console()


@app.command()
def generate(
    topic: str = typer.Argument(..., help="Video topic"),
    duration: int = typer.Option(60, "--duration", "-d", min=20, max=120),
    lang: str = typer.Option("en", "--lang", "-l", help="en | zh"),
    aspect: list[str] = typer.Option(
        ["9:16", "16:9"], "--aspect", "-a", help="9:16 and/or 16:9"
    ),
) -> None:
    """Generate a video end-to-end."""
    brief = TopicBrief(topic=topic, duration_sec=duration, language=Language(lang))
    wf = VideoGenerationWorkflow()
    job = wf.submit(brief)
    console.print(f"[bold cyan]Job submitted:[/] {job.job_id}")
    aspects = [AspectRatio(a) for a in aspect]
    job = wf.run(job.job_id, aspects=aspects)
    console.print(f"[bold green]Done.[/] Status: {job.status.value}")
    for r in job.renders:
        console.print(f"  {r.aspect.value}  ->  {r.path}")


@app.command("list")
def list_jobs() -> None:
    store = JobStore()
    table = Table("job_id", "status", "topic", "renders")
    for jid in store.list_ids():
        j = store.load(jid)
        table.add_row(
            j.job_id, j.status.value, j.brief.topic[:50], str(len(j.renders))
        )
    console.print(table)


@app.command()
def show(job_id: str) -> None:
    store = JobStore()
    j = store.load(job_id)
    console.print_json(j.model_dump_json())


if __name__ == "__main__":
    app()
