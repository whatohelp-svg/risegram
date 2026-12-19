"""Apply a narrowly-scoped brand transform before building the pinned Web A tree."""

from pathlib import Path
import shutil
import sys


def insert_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"Unexpected Web A source; cannot apply branding at {old!r}")
    return source.replace(old, new, 1)


def brand_ui(root: Path) -> None:
    modern = root / "src/util/localization/index.ts"
    legacy = root / "src/util/oldLangProvider.ts"
    modern_text = modern.read_text(encoding="utf-8")
    legacy_text = legacy.read_text(encoding="utf-8")
    modern_text = insert_once(
        modern_text, "import { createCallbackManager } from '../callbacks';",
        "import { brandOwnUiString } from '../ui-branding';\nimport { createCallbackManager } from '../callbacks';",
    )
    modern_text = insert_once(
        modern_text, "  return string;\n}\n\nfunction processTranslation(",
        "  return string && brandOwnUiString(langKey, string);\n}\n\nfunction processTranslation(",
    )
    legacy_text = insert_once(
        legacy_text, "import { createCallbackManager } from './callbacks';",
        "import { createCallbackManager } from './callbacks';\nimport { brandOwnUiString } from './ui-branding';",
    )
    legacy_text = insert_once(
        legacy_text, "  if (value !== undefined) {\n    const formattedValue",
        "  const branded = brandOwnUiString(key, template);\n"
        "  if (value !== undefined) {\n    const formattedValue",
    )
    legacy_text = insert_once(
        legacy_text, "processTemplate(template, formattedValue)", "processTemplate(branded, formattedValue)",
    )
    legacy_text = insert_once(legacy_text, "  return template;\n}", "  return branded;\n}")
    modern.write_text(modern_text, encoding="utf-8")
    legacy.write_text(legacy_text, encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("ui-branding.ts"), root / "src/util/ui-branding.ts")


if __name__ == "__main__":
    brand_ui(Path(sys.argv[1]))
