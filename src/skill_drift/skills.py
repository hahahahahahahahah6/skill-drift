"""Deterministic discovery and deliberately small frontmatter parser."""
from dataclasses import dataclass
from pathlib import Path
import os
import re

SKIP = {'.git', 'node_modules', 'dist', '__pycache__', '.venv', 'venv'}

@dataclass
class Skill:
    directory: Path
    metadata: dict
    body: str
    body_line: int
    error: str = ''
    missing_frontmatter: bool = False


def discover(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError('audit path must be an existing directory')
    found = []
    def walk_error(error):
        raise ValueError(str(error))
    for directory, dirs, files in os.walk(root, onerror=walk_error):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        if 'SKILL.md' in files:
            found.append(Path(directory))
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def scalar(value):
    value = value.strip()
    if not value:
        return ''
    if value[0] in "\"'":
        quote = value[0]
        result = []
        i = 1
        while i < len(value):
            char = value[i]
            if char == quote:
                if quote == "'" and i + 1 < len(value) and value[i + 1] == "'":
                    result.append("'")
                    i += 2
                    continue
                tail = value[i + 1:].strip()
                if tail and not tail.startswith('#'):
                    raise ValueError('unexpected text after quoted scalar')
                return ''.join(result)
            if quote == '"' and char == '\\':
                i += 1
                if i >= len(value) or value[i] not in ('"', '\\', 'n'):
                    raise ValueError('unsupported quoted escape')
                char = '\n' if value[i] == 'n' else value[i]
            result.append(char)
            i += 1
        raise ValueError('unterminated quoted scalar')
    value = re.split(r'\s+#', value, maxsplit=1)[0].rstrip()
    if re.search(r'(^|\s)[&*!](?=\S)|^[>\[\]{}|]|^[-?]\s', value):
        raise ValueError('unsupported complex YAML scalar')
    return value


def value_of(value):
    value = value.strip()
    if value.startswith('['):
        if not value.endswith(']'):
            raise ValueError('unterminated flow list')
        items = []
        start = 1
        quote = None
        i = 1
        while i < len(value) - 1:
            char = value[i]
            if quote == '"' and char == '\\':
                i += 2
                continue
            if char == quote:
                if quote == "'" and i + 1 < len(value) - 1 and value[i + 1] == "'":
                    i += 2
                    continue
                quote = None
            elif quote is None and char in "\"'":
                quote = char
            elif quote is None and char == ',':
                items.append(scalar(value[start:i]))
                start = i + 1
            i += 1
        if quote:
            raise ValueError('unterminated quoted scalar')
        if value[start:-1].strip():
            items.append(scalar(value[start:-1]))
        return items
    return scalar(value)


def block_value(lines, style):
    nonempty = [len(line) - len(line.lstrip(' ')) for line in lines if line.strip()]
    indent = min(nonempty) if nonempty else 0
    parts = [line[indent:] if line.strip() else '' for line in lines]
    if style[0] == '|':
        text = '\n'.join(parts)
    else:
        text = ''
        for i, part in enumerate(parts):
            if i:
                text += ' ' if part and parts[i - 1] else '\n'
            text += part
    if parts:
        text += '\n'
    if style.endswith('-'):
        return text.rstrip('\n')
    if style.endswith('+'):
        return text
    return text.rstrip('\n') + '\n' if parts else ''

def read_skill(directory):
    directory = Path(directory)
    try:
        lines = (directory / 'SKILL.md').read_text(encoding='utf-8-sig').splitlines()
        if not lines or lines[0] != '---':
            return Skill(directory, {}, '\n'.join(lines), 1, missing_frontmatter=True)
        try:
            end = lines.index('---', 1)
        except ValueError:
            raise ValueError('frontmatter has no closing --- line')
        metadata = {}
        current = None
        nested_indent = None
        front = lines[1:end]
        i = 0
        while i < len(front):
            line = front[i]
            number = i + 2
            i += 1
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            item = re.fullmatch(r' +-\s+(.+)', line)
            nested = re.fullmatch(r' +([A-Za-z_][\w-]*):\s*(.*)', line)
            if item and current:
                if metadata[current] == '':
                    metadata[current] = []
                if not isinstance(metadata[current], list):
                    raise ValueError('list under nonempty scalar')
                metadata[current].append(value_of(item[1]))
                continue
            if nested and current:
                indent = len(line) - len(line.lstrip(' '))
                if nested_indent is None:
                    nested_indent = indent
                elif indent != nested_indent:
                    raise ValueError('multi-level nesting is unsupported')
                if metadata[current] == '':
                    metadata[current] = {}
                if not isinstance(metadata[current], dict):
                    raise ValueError('map under nonempty scalar')
                key = nested[1]
                if key in metadata[current]:
                    raise ValueError('duplicate nested key: ' + key)
                if not nested[2].strip():
                    raise ValueError('nested values must be scalars')
                result = value_of(nested[2])
                if not isinstance(result, str):
                    raise ValueError('nested values must be scalars')
                metadata[current][key] = result
                continue
            match = re.fullmatch(r'([A-Za-z_][\w-]*):\s*(.*)', line)
            if not match:
                raise ValueError('unsupported YAML at line %s' % number)
            current = match[1]
            nested_indent = None
            if current in metadata:
                raise ValueError('duplicate frontmatter key: ' + current)
            value = match[2].strip()
            if re.fullmatch(r'[|>][+-]?', value):
                block = []
                while i < len(front) and (not front[i].strip() or front[i].startswith(' ')):
                    block.append(front[i])
                    i += 1
                metadata[current] = block_value(block, value)
            else:
                metadata[current] = value_of(value)
        for key in ('name', 'description'):
            if key in metadata and not isinstance(metadata[key], str):
                raise ValueError(key + ' must be a scalar')
        return Skill(directory, metadata, '\n'.join(lines[end+1:]), end+2)
    except (OSError, UnicodeError, ValueError) as error:
        return Skill(directory, {}, '', 1, error=str(error))
