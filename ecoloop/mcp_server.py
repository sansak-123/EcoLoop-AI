"""FastMCP tool surface for an OSS LLM (Qwen/Ollama or compatible client)."""
from __future__ import annotations

import json
import os
import re
import shutil
from collections import Counter
from pathlib import Path

from .controller import clamp
from .grid import outlook

ROOT = Path(os.environ.get("ECOLOOP_OUTPUT_PATH", ""))
if not ROOT:
    candidate = Path("outputs/energyplus/live_agent")
    ROOT = candidate if candidate.exists() else Path("outputs/latest")
ALLOWED_FIELDS = {"Schedule:Compact": {"Field 4", "Field 6"}, "ZoneControl:Thermostat": {"Control 1 Object Type"}}


def _tail_errors(path: Path, lines: int) -> str:
    content = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-lines:]
    grouped = Counter(line.strip() for line in content if "Warning" in line or "Severe" in line or "Fatal" in line)
    return "\n".join(f"[{count}x] {message}" for message, count in grouped.items()) or "No warning, severe, or fatal messages found."


try:
    from fastmcp import FastMCP
    mcp = FastMCP("EcoLoop Building Agent")

    @mcp.tool()
    def get_building_state() -> dict:
        """Return current compact telemetry for the building-control decision."""
        rows = list(__import__("csv").DictReader((ROOT / "telemetry.csv").open(encoding="utf-8")))
        last_hour = max(int(r["hour"]) for r in rows)
        return {"hour": last_hour, "zones": [r for r in rows if int(r["hour"]) == last_hour]}

    @mcp.tool()
    def get_grid_context(hour: int) -> list[dict]:
        """Next six hours of grid carbon intensity and tariff."""
        return outlook(hour)

    @mcp.tool()
    def set_zone_setpoints(zone: str, heating_c: float, cooling_c: float, reason: str, source: str = "mcp_llm") -> dict:
        """Validate a supervisory action and append it to the public decision ledger."""
        heat, cool = clamp(heating_c, cooling_c)
        if not reason.strip():
            raise ValueError("A human-readable reason is mandatory.")
        record = {"zone": zone, "heating_c": heat, "cooling_c": cool, "reason": reason, "source": source}
        ROOT.mkdir(parents=True, exist_ok=True)
        with (ROOT / "decision_ledger.jsonl").open("a", encoding="utf-8") as f: f.write(json.dumps(record) + "\n")
        return {"accepted": True, "action": record}

    @mcp.tool()
    def read_simulation_errors(path: str = "outputs/energyplus/eplusout.err", tail_lines: int = 40) -> str:
        """Return a severity-filtered, de-duplicated EnergyPlus error-log tail."""
        return _tail_errors(Path(path), tail_lines)

    @mcp.tool()
    def patch_idf(object_type: str, name: str, field: str, value: str, path: str = "models/medium_office_agent.idf") -> dict:
        """Create a backed-up, auditable single-field patch; rejects non-whitelisted edits."""
        if field not in ALLOWED_FIELDS.get(object_type, set()):
            raise ValueError("Field is outside the safe repair whitelist.")
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(target)
        backup = target.with_suffix(target.suffix + ".bak")
        shutil.copy2(target, backup)

        content = target.read_text(encoding="utf-8")
        lines = content.splitlines()
        patched = False
        in_block = False
        block_lines: list[str] = []
        object_name = None
        out_lines: list[str] = []

        def extract_name(block: list[str]) -> str | None:
            for line in block[1:]:
                if "!- Name" in line or "!- Zone or ZoneList Name" in line or "!- Control 1 Name" in line:
                    return line.split("!")[0].strip().rstrip(",").strip()
            return None

        def patch_line(line: str) -> str | None:
            if "!" not in line:
                return None
            before, comment = line.split("!", 1)
            if field not in comment:
                return None
            comma_idx = before.rfind(",")
            if comma_idx < 0:
                return None
            return before[:comma_idx + 1] + " " + str(value) + " !" + comment

        for line in lines:
            if not in_block:
                if line.strip().lower().startswith(object_type.lower()):
                    in_block = True
                    block_lines = [line]
                    object_name = None
                    continue
                out_lines.append(line)
                continue
            block_lines.append(line)
            if ";" in line:
                object_name = extract_name(block_lines)
                if object_name == name:
                    for idx, block_line in enumerate(block_lines):
                        patched_line = patch_line(block_line)
                        if patched_line is not None:
                            block_lines[idx] = patched_line
                            patched = True
                            break
                    if not patched:
                        raise ValueError(f"Could not patch field '{field}' in object '{name}' of type '{object_type}'.")
                out_lines.extend(block_lines)
                in_block = False
                continue
        if not patched:
            raise ValueError(f"Object '{name}' of type '{object_type}' not found in {target}.")
        target.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
        audit = {"object_type": object_type, "name": name, "field": field, "value": value, "backup": str(backup), "status": "patched"}
        return audit

    if __name__ == "__main__":
        mcp.run()
except ImportError:
    if __name__ == "__main__":
        raise SystemExit("Install requirements.txt to run the FastMCP server.")
