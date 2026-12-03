"""Build report/report.pdf (IEEE conference style) from report/report.md.

1. Run the numbers audit (report/audit_numbers.py); it rewrites Appendix A in report.md and stops the
   build if any reported number does not match its source file or any number is uncovered.
2. pandoc report.md -> report/_build/report.tex (template ieee-template.tex, filter ieee.lua, natbib).
3. xelatex, bibtex (IEEEtran.bst), xelatex, xelatex in report/_build/; copy the PDF to report/report.pdf.

Needs pandoc >= 3 and a TeX distribution with IEEEtran (MiKTeX or TeX Live).
Run from the project root:  .venv\\Scripts\\python.exe report\\build_report.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "_build"


def find(exe: str, extra: list[Path]) -> str:
    hit = shutil.which(exe)
    if hit:
        return hit
    for d in extra:
        cand = d / (exe + (".exe" if os.name == "nt" else ""))
        if cand.exists():
            return str(cand)
    sys.exit(f"{exe} not found; install it or add it to PATH")


def with_doi_notes(bib: str) -> str:
    """IEEEtran.bst ignores the doi field; IEEE style prints 'doi: ...', so copy each DOI into note."""
    import re

    out = []
    for entry in re.split(r"(?=\n@)", bib):
        m = re.search(r"\bdoi\s*=\s*\{([^}]*)\}", entry)
        if m:
            doi = f"doi: \\nolinkurl{{{m.group(1)}}}"
            if re.search(r"\bnote\s*=", entry):
                entry = re.sub(r"(\bnote\s*=\s*\{)", lambda n: n.group(1) + doi + ", ", entry, count=1)
            else:
                entry = re.sub(r"\n\}\s*$", lambda _: f",\n  note = {{{doi}}}\n}}\n", entry.rstrip() + "\n")
        out.append(entry)
    return "".join(out)


def run(cmd: list[str], cwd: Path) -> None:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout[-4000:], r.stderr[-4000:])
        sys.exit(f"failed: {' '.join(cmd)}")


def main() -> None:
    audit = subprocess.run([sys.executable, str(HERE / "audit_numbers.py")], capture_output=True, text=True)
    print(audit.stdout.strip())
    if audit.returncode != 0:
        sys.exit("numbers audit failed; PDF not built")

    local = Path(os.environ.get("LOCALAPPDATA", ""))
    pandoc = find("pandoc", [local / "Pandoc"])
    xelatex = find("xelatex", [local / "Programs/MiKTeX/miktex/bin/x64"])
    bibtex = find("bibtex", [local / "Programs/MiKTeX/miktex/bin/x64"])

    BUILD.mkdir(exist_ok=True)
    run([pandoc, str(HERE / "report.md"), "-f", "markdown", "-t", "latex", "--standalone",
         "--template", str(HERE / "ieee-template.tex"), "--lua-filter", str(HERE / "ieee.lua"),
         "--natbib", "-o", str(BUILD / "report.tex")], HERE)
    (BUILD / "references.bib").write_text(with_doi_notes((HERE / "references.bib").read_text(encoding="utf-8")),
                                          encoding="utf-8")
    tex = (BUILD / "report.tex").read_text(encoding="utf-8").replace("\\bibliography{../references}", "\\bibliography{references}")
    (BUILD / "report.tex").write_text(tex, encoding="utf-8")
    xe = [xelatex, "-interaction=nonstopmode", "-halt-on-error", "report.tex"]
    run(xe, BUILD)
    run([bibtex, "report"], BUILD)
    run(xe, BUILD)
    run(xe, BUILD)
    shutil.copy(BUILD / "report.pdf", HERE / "report.pdf")
    log = (BUILD / "report.log").read_text(encoding="utf-8", errors="replace")
    warn = [ln for ln in log.splitlines() if "undefined" in ln.lower() or "Overfull \\hbox" in ln]
    print(f"built {HERE / 'report.pdf'}; {len(warn)} undefined-reference / overfull-box warnings")
    for ln in warn[:20]:
        print("  ", ln)


if __name__ == "__main__":
    main()
