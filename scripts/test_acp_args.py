#!/usr/bin/env python3
"""Check that launch arguments survive the `tern acp` rewrite in lib/resume.luau."""
import argparse
import base64
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

ACP = "{auto_acp = true}"
# (what must hold, argv as harnesses::launch builds it, expected command, agent settings).
# None: the original command is kept, so nothing is lost.
CASES = [
    ("Claude keeps its model and every folder",
     ["/bin/claude", "--model", "opus", "--add-dir", "/work/b", "/work/c d", "/work/e"],
     'tern acp claude --model opus --add-dir /work/b --add-dir "/work/c d" --add-dir /work/e', ACP),
    ("Codex keeps its model and every folder; the tab carries --cd",
     ["/bin/codex", "--cd", "/work/a", "--model", "gpt-5", "--add-dir", "/work/b", "--add-dir", "/work/c"],
     "tern acp codex --model gpt-5 --add-dir /work/b --add-dir /work/c", ACP),
    ("a flag after Claude's folder list is not a folder",
     ["/bin/claude", "--add-dir", "/work/b", "/work/c", "--model", "opus"],
     "tern acp claude --add-dir /work/b --add-dir /work/c --model opus", ACP),
    ("a model name with brackets is quoted",
     ["/bin/claude", "--model", "opus[1m]"], 'tern acp claude --model "opus[1m]"', ACP),
    ("folders with Chinese and emoji names are kept",
     ["/bin/claude", "--model", "opus", "--add-dir", "/work/项目 一", "/work/表情😀", "/work/café"],
     'tern acp claude --model opus --add-dir "/work/项目 一" --add-dir "/work/表情😀" --add-dir "/work/café"', ACP),
    ("a Chinese primary folder does not stop the rewrite",
     ["/bin/codex", "--cd", "/work/前端", "--model", "gpt-5"], "tern acp codex --model gpt-5", ACP),
    ("a launch without options is rewritten", ["/bin/claude"], "tern acp claude", ACP),
    ("a resume is rewritten", ["claude", "--resume", "abc-1"], "tern acp claude --resume abc-1", ACP),
    ("an unknown flag keeps the CLI", ["/bin/claude", "--unknown", "x"], None, ACP),
    ("a flag without its value keeps the CLI", ["/bin/claude", "--model"], None, ACP),
    ("a value the shell would expand keeps the CLI", ["/bin/claude", "--model", "$(id)"], None, ACP),
    ("a folder the shell would expand keeps the CLI", ["/bin/claude", "--add-dir", "/work/$HOME"], None, ACP),
    ("a curly quote, which PowerShell reads as a double quote, keeps the CLI",
     ["/bin/claude", "--add-dir", "/work/a“b"], None, ACP),
    ("keep_tui keeps the CLI", ["/bin/claude", "--model", "opus"], None, '{auto_acp = true, keep_tui = {"claude"}}'),
    ("auto_acp off keeps the CLI", ["/bin/claude", "--model", "opus"], None, "{auto_acp = false}"),
    ("other tools keep their CLI", ["/bin/omp", "--cwd", "/work/a", "--model", "opus"], None, ACP),
]


def lua(value: bytes) -> str:
    return '"' + "".join(f"\\{byte:03d}" for byte in value) + '"'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", default="luau")
    args = parser.parse_args()
    runtime = shutil.which(args.runtime)
    if runtime is None:
        parser.error(f"Luau runtime not found: {args.runtime}")
    source = (Path(__file__).resolve().parent.parent / "lib/resume.luau").read_text(encoding="utf-8")
    decoded, checks = [], []
    for name, argv, expected, agents in CASES:
        # The two forms harnesses::launch_command emits: shell_join text and, on Windows,
        # an encoded PowerShell script.
        script = ("& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in argv) + "; exit $LASTEXITCODE").encode("utf-16-le")
        encoded = base64.b64encode(script).decode()
        decoded.append(f"[{lua(encoded.encode())}] = {lua(script)}")
        for form, command in (("Unix", shlex.join(argv)), ("Windows", f"powershell.exe -NoProfile -EncodedCommand {encoded}")):
            want = command if expected is None else expected
            checks.append(f"check({lua(f'{name} ({form})'.encode())}, {lua(command.encode())}, {agents}, {lua(want.encode())})")
    fixture = (
        "local decoded = {" + ", ".join(decoded) + "}\n"
        "tern = {base64 = {decode = function(text) return decoded[text] end}}\n"
        "local resume = (function()\n" + source + "\nend)()\n"
        "local failed = 0\n"
        "local function check(name, command, agents, want)\n"
        "    local got = resume.command(command, agents)\n"
        "    if got ~= want then failed += 1; print('FAIL ' .. name .. '\\n  want: ' .. want .. '\\n  got:  ' .. got) end\n"
        "end\n" + "\n".join(checks) + "\n"
        f"assert(failed == 0, failed .. ' of {len(checks)} checks failed')\n"
        f"print('ACP arguments: {len(checks)} checks passed (no agent started)')\n"
    )
    with tempfile.TemporaryDirectory(prefix="acp-args-") as directory:
        file = Path(directory) / "acp-args.luau"
        file.write_text(fixture, encoding="utf-8")
        return subprocess.run([runtime, str(file)], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
