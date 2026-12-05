"""Fill {{code ...}}, {{excerpt ...}} and {{js ...}} placeholders with the REAL source.

    python fill_snippets.py TEMPLATE REPO OUTPUT

{{code PATH NAME}}                       a whole top-level def/class (NAME may be Class.method)
{{excerpt PATH LABEL | START | END}}     from the line containing START to the next line containing END
{{js PATH LABEL | START | END}}          same, for JavaScript; END "^" = the next line that is exactly "}"
Fails loudly if anything is not found, so the guide can never show code that doesn't exist.
"""

import ast
import re
import sys
from pathlib import Path

TAG_RE = re.compile(r"^\{\{(code|excerpt|js) (.+?)\}\}$", re.MULTILINE)


def find_node(tree: ast.Module, name: str) -> ast.AST:
    body = tree.body
    node = None
    for part in name.split("."):
        node = next(
            (
                n
                for n in body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == part
            ),
            None,
        )
        if node is None:
            raise SystemExit(f"not found: {name}")
        body = getattr(node, "body", [])
    return node


def code_block(repo: Path, path: str, name: str) -> str:
    lines = (repo / path).read_text().split("\n")
    node = find_node(ast.parse("\n".join(lines)), name)
    start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
    kind = "class" if isinstance(node, ast.ClassDef) else "function"
    snippet = "\n".join(lines[start - 1 : node.end_lineno])
    return caption(path, f"{kind} <code>{name}</code>", start, node.end_lineno) + fence("python", snippet)


def excerpt_block(repo: Path, path: str, spec: str, lang: str) -> str:
    label, start_text, end_text = (part.strip() for part in spec.split("|"))
    lines = (repo / path).read_text().split("\n")
    start = next((i for i, line in enumerate(lines) if start_text in line), None)
    if start is None:
        raise SystemExit(f"start not found in {path}: {start_text}")
    if end_text == "^":
        end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    else:
        end = next((i for i in range(start, len(lines)) if end_text in lines[i]), None)
        if end is None:
            raise SystemExit(f"end not found in {path}: {end_text}")
    snippet = "\n".join(lines[start : end + 1])
    where = f"<code>{label}</code>"
    return caption(path, f"in {where}", start + 1, end + 1) + fence(lang, snippet)


def caption(path: str, what: str, start: int, end: int) -> str:
    return f'<p class="src">File <code>{path}</code> · {what} · lines {start}–{end}</p>\n\n'


def fence(lang: str, code: str) -> str:
    return f"```{lang}\n{code}\n```"


def main() -> None:
    template, repo, output = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])

    def replace(match: re.Match) -> str:
        kind, args = match.group(1), match.group(2)
        path, _, rest = args.partition(" ")
        if kind == "code":
            return code_block(repo, path, rest.strip())
        return excerpt_block(repo, path, rest, "python" if kind == "excerpt" else "js")

    text = TAG_RE.sub(replace, template.read_text())
    left = re.findall(r"\{\{(?:code|excerpt|js) ", text)
    if left:
        raise SystemExit(f"unfilled placeholders: {len(left)}")
    output.write_text(text)
    snippets = len(TAG_RE.findall(template.read_text()))
    print(f"wrote {output} ({len(text.splitlines())} lines, {snippets} snippets)")


if __name__ == "__main__":
    main()
