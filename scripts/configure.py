import os
from pathlib import Path
from secrets import token_hex

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text(encoding="utf-8")
flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
with os.fdopen(
    os.open(root / ".env", flags, 0o600), "w", encoding="utf-8", newline="\n"
) as target:
    target.write(
        template.replace(
            "replace-with-a-random-password",
            token_hex(32),
        ).replace("replace-with-a-different-random-password", token_hex(32))
    )
print("Created .env with separate generated PostgreSQL passwords.")
