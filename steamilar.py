from ast import Mult
import json
import typing as t

from rich import print
from rich.panel import Panel, Text
from rich.console import Console
from rich.progress import Progress, BarColumn, TextColumn, TimeElapsedColumn
import click

import parser
import scraper


@click.command()
@click.argument("expression", type=str)
@click.option(
    "-f",
    "--format",
    type=click.Choice(["rich", "json"]),
    default="rich",
    help="Output format.",
)
@click.option(
    "--per-page",
    type=click.IntRange(25, 100, clamp=True),
    default=100,
    help="Results per page.",
)
@click.option(
    "--max-pages",
    type=click.IntRange(1, 5),
    default=2,
    help="Max pages per search query.",
)
@click.option(
    "--exclude",
    type=click.Choice(["none", "free", "no_reviews", "low_reviews"]),
    default=["free", "low_reviews"],
    multiple=True,
    help="Exclusion filters.",
)
def cli(
    expression: str,
    format: str,
    per_page: int,
    max_pages: int,
    exclude: list[str],
) -> None:
    console = Console()

    progress = Progress(
        BarColumn(bar_width=20),
        TimeElapsedColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=False,
    )
    with progress:
        work_task_id = progress.add_task("Working...", total=None)

        parse_task_id = progress.add_task("  Parsing expression", total=None)

        queries = parser.parse(expression)

        progress.update(
            parse_task_id, total=1, completed=1, description=f"  Parsed expression into {len(queries)} queries."
        )

        results: dict[int, dict] = {}
        for query in queries:
            search_task_id = progress.add_task(f"  Searching for {query}", total=None)

            search_results = scraper.search(
                query,
                per_page=per_page,
                max_pages=max_pages,
                exclude=exclude,
                progress=progress,
                progress_task_id=search_task_id,
            )

            results.update({r["appid"]: r for r in search_results})

            progress.update(
                search_task_id, description=f"  Found {len(search_results)} results for {query}", total=1, completed=1
            )

        progress.update(work_task_id, total=1, completed=1)

    search_tags = set([t.name for q in queries for t in q.tags])

    def sort_key(r: dict[str, t.Any]) -> int:
        tags_count = len(set(t["name"].lower() for t in r["tags"]) & search_tags)
        reviews_count = r["reviews_count"]

        return (tags_count * 0.9) + (reviews_count * 0.1)

    sorted_results = sorted(
        results.values(),
        key=sort_key,
        reverse=True,
    )

    if format == "json":
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for r in sorted_results:
            content = Text()

            if r["sentiment"] is not None:
                sentiment_value = r["sentiment"].lower()
                if "pos" in sentiment_value:
                    sentiment_style = "bold green"
                elif "neg" in sentiment_value:
                    sentiment_style = "bold red"
                else:
                    sentiment_style = "bold yellow"
                sentiment = Text(f"{r['sentiment']}", style=sentiment_style)
            else:
                sentiment = Text("N/A ", style="dim")
            sentiment.set_length(25)
            content.append(sentiment)

            reviews = Text(f" ↑{r['positive_reviews_count']}  ↓{r['negative_reviews_count']} ")
            content.append(reviews)

            url = Text(f"{r['appid']} ⇗", style=f"link {r['url']}")

            spacer = Text(" " * (120 - 4 - len(content) - len(url)))
            content.append(spacer)

            content.append(url)

            description = Text(f"\n\n{r['description']}")
            content.append(description)

            tags = Text("\n\n")
            tags_count = len(r["tags"])
            for index, tag in enumerate(r["tags"]):
                if tag["name"].lower() in search_tags:
                    tags.append(Text(tag["name"]))
                else:
                    tags.append(Text(tag["name"], style="dim"))

                if index < tags_count - 1:
                    tags.append(Text(", "))
            content.append(tags)

            print(
                Panel(
                    content,
                    title=f"[bold]{r['name']}[/bold] ({r['release_date']})",
                    title_align="left",
                    width=120,
                )
            )


if __name__ == "__main__":
    cli()
