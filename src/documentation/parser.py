"""Markdown documentation parser extracting links, headings, env vars, and code snippets."""

from dataclasses import dataclass, field
import re
from typing import Sequence

from src.documentation.models import ExtractedCommandSnippet


LINK_REGEX = re.compile(r"""\[([^\]]+)\]\(([^)]+)\)""")
HEADING_REGEX = re.compile(r"""^(#{1,6})\s+(.+)$""", re.MULTILINE)
ENV_VAR_DOC_REGEX = re.compile(r"""`([A-Z0-9_]{3,})`""")
CODE_BLOCK_REGEX = re.compile(r"""```([a-zA-Z0-9_-]*)\n(.*?)```""", re.DOTALL)


@dataclass(frozen=True)
class ParsedDocSection:
    """A heading and its content in markdown."""

    level: int
    title: str
    line_number: int


@dataclass(frozen=True)
class ParsedDocLink:
    """A hyperlink parsed from markdown."""

    text: str
    target: str
    line_number: int
    is_relative_file: bool


@dataclass(frozen=True)
class ParsedMarkdownDocument:
    """Structured representation of a markdown documentation file."""

    file_path: str
    raw_content: str
    sections: tuple[ParsedDocSection, ...]
    file_links: tuple[ParsedDocLink, ...]
    env_vars_mentioned: frozenset[str]
    command_snippets: tuple[ExtractedCommandSnippet, ...]


class MarkdownDocParser:
    """Parses markdown files into structured sections, links, env vars, and command snippets."""

    def parse(self, file_path: str, content: str) -> ParsedMarkdownDocument:
        """Parses a single markdown document."""
        lines = content.splitlines()

        # 1. Extract Headings
        sections: list[ParsedDocSection] = []
        for line_num, line in enumerate(lines, start=1):
            m = re.match(r"""^(#{1,6})\s+(.+)$""", line)
            if m:
                level = len(m.group(1))
                title = m.group(2).strip()
                sections.append(ParsedDocSection(level=level, title=title, line_number=line_num))

        # 2. Extract Links
        file_links: list[ParsedDocLink] = []
        for line_num, line in enumerate(lines, start=1):
            for match in LINK_REGEX.finditer(line):
                link_text = match.group(1).strip()
                target = match.group(2).strip()
                # Determine if target is relative file path (not an HTTP link, anchor, or mailto)
                is_relative = not (
                    target.startswith("http://")
                    or target.startswith("https://")
                    or target.startswith("#")
                    or target.startswith("mailto:")
                    or target.startswith("ftp://")
                )
                # Strip anchor or params from target if relative
                cleaned_target = target.split("#")[0].split("?")[0] if is_relative else target
                if cleaned_target:
                    file_links.append(
                        ParsedDocLink(
                            text=link_text,
                            target=cleaned_target,
                            line_number=line_num,
                            is_relative_file=is_relative,
                        )
                    )

        # 3. Extract Env Vars
        env_vars_mentioned: set[str] = set()
        for match in ENV_VAR_DOC_REGEX.finditer(content):
            var = match.group(1).strip()
            if not var.isdigit() and len(var) >= 3:
                env_vars_mentioned.add(var)

        # 4. Extract Code Blocks & Command Snippets
        command_snippets: list[ExtractedCommandSnippet] = []
        # Walk lines to identify code block line numbers
        in_code_block = False
        block_lang = ""
        block_lines: list[str] = []
        block_start_line = 1

        for line_num, line in enumerate(lines, start=1):
            if line.startswith("```"):
                if not in_code_block:
                    in_code_block = True
                    block_lang = line.lstrip("`").strip().lower()
                    block_start_line = line_num
                    block_lines = []
                else:
                    in_code_block = False
                    # Process completed block
                    if block_lang in {"bash", "sh", "shell", "zsh", "powershell", "ps1"}:
                        for offset, cmd_line in enumerate(block_lines):
                            stripped = cmd_line.strip()
                            if stripped and not stripped.startswith("#"):
                                # Strip shell prompt prefixes (e.g. "$ pytest" -> "pytest")
                                if stripped.startswith("$ "):
                                    stripped = stripped[2:].strip()
                                elif stripped.startswith("> "):
                                    stripped = stripped[2:].strip()

                                command_snippets.append(
                                    ExtractedCommandSnippet(
                                        command=stripped,
                                        language=block_lang,
                                        source_file=file_path,
                                        line_number=block_start_line + 1 + offset,
                                        is_executable=True,
                                    )
                                )
            elif in_code_block:
                block_lines.append(line)

        return ParsedMarkdownDocument(
            file_path=file_path,
            raw_content=content,
            sections=tuple(sections),
            file_links=tuple(file_links),
            env_vars_mentioned=frozenset(env_vars_mentioned),
            command_snippets=tuple(command_snippets),
        )
