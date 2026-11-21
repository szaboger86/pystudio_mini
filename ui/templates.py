# ui/templates.py
# ---------------

"""Új fájlok kezdőtartalma a kiterjesztés szerint ({name} = a fájl neve kiterjesztés nélkül)."""

from pathlib import Path

TEMPLATES: dict[str, str] = {
    ".html": """<!DOCTYPE html>
<html lang="hu">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{name}</title>
    <link rel="stylesheet" href="style.css">
</head>
<body>
    <h1>{name}</h1>

</body>
</html>
""",
    ".md": "# {name}\n\n",
    ".css": "/* {name}.css */\n\n",
    ".sh": "#!/usr/bin/env bash\nset -euo pipefail\n\n",
    ".py": '"""{name}"""\n\n',
}
TEMPLATES[".htm"] = TEMPLATES[".html"]
TEMPLATES[".markdown"] = TEMPLATES[".md"]

# Ezek futtathatóként jönnek létre
EXECUTABLE_SUFFIXES = {".sh"}


def template_for(path: Path) -> str:
    return TEMPLATES.get(path.suffix.lower(), "").replace("{name}", path.stem)
