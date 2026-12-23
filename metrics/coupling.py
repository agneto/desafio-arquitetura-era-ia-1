"""Mede o acoplamento de app/helpdesk/ pela régua do requisito 3 e desenha o gráfico A × I.

Uso:
    python3 metrics/coupling.py <pasta helpdesk de qualquer checkout> <nome>

Grava metrics/results/<nome>.csv (component,ca,ce,i,a,d) e metrics/results/<nome>.svg.
Só usa a biblioteca padrão (Python 3.9+): lê o código com `ast`, sem importar nada dele.

A régua:
- componente: cada módulo .py da pasta, incluindo subpastas, exceto __init__.py, identificado pelo
  caminho com pontos relativo à pasta (ex.: adapters.gateway);
- dependência: um import, relativo ou absoluto, que resolve para outro componente
  (ex.: `from ..ports import Gateway`, `from helpdesk import config`, `import helpdesk.config`).
  Bibliotecas externas e da biblioteca padrão não contam. Vale o import em qualquer ponto do módulo;
- Ca: quantos componentes importam este; Ce: quantos este importa (componentes distintos);
- I = Ce / (Ce + Ca), ou 0 quando os dois são zero;
- A = classes abstratas (com typing.Protocol ou abc.ABC entre as bases diretas) / total de classes
  do módulo, ou 0 quando o módulo não tem classes;
- D = |A + I - 1|. I, A e D são calculados sem arredondar e gravados com round(x, 2).
"""

import ast
import csv
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
ABSTRACT_BASES = {"Protocol", "ABC"}


def components_of(root: Path) -> dict[str, Path]:
    found = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py" or "__pycache__" in path.parts:
            continue
        dotted = ".".join(path.relative_to(root).with_suffix("").parts)
        found[dotted] = path
    return found


def resolve(node: ast.AST, component: str, package_name: str, known: set[str]) -> set[str]:
    """Componentes para os quais um nó de import aponta."""
    targets = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            targets.append(alias.name)
        absolute = True
    else:
        absolute = node.level == 0
        if absolute:
            base = node.module or ""
        else:
            package = component.split(".")[:-1]  # o pacote do módulo atual
            up = node.level - 1
            if up > len(package):
                return set()
            parts = package[:len(package) - up] if up else package
            base = ".".join(parts + ([node.module] if node.module else []))
        prefix = base
        targets.append(prefix)
        for alias in node.names:
            targets.append(f"{prefix}.{alias.name}" if prefix else alias.name)

    found = set()
    for target in targets:
        if absolute:
            if target == package_name or not target.startswith(package_name + "."):
                continue
            target = target[len(package_name) + 1:]
        if target in known and target != component:
            found.add(target)
    return found


def base_name(base: ast.expr) -> str:
    if isinstance(base, ast.Subscript):  # Protocol[T]
        base = base.value
    if isinstance(base, ast.Attribute):  # typing.Protocol, abc.ABC
        return base.attr
    if isinstance(base, ast.Name):
        return base.id
    return ""


def measure(root: Path) -> list[dict]:
    root = root.resolve()
    package_name = root.name
    components = components_of(root)
    known = set(components)
    efferent = {name: set() for name in components}
    classes = {name: (0, 0) for name in components}

    for name, path in components.items():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        total = abstract = 0
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                efferent[name] |= resolve(node, name, package_name, known)
            elif isinstance(node, ast.ClassDef):
                total += 1
                if any(base_name(b) in ABSTRACT_BASES for b in node.bases):
                    abstract += 1
        classes[name] = (abstract, total)

    afferent = {name: {other for other, deps in efferent.items() if name in deps} for name in components}
    rows = []
    for name in sorted(components):
        ca, ce = len(afferent[name]), len(efferent[name])
        instability = ce / (ce + ca) if ce + ca else 0.0
        abstract, total = classes[name]
        abstractness = abstract / total if total else 0.0
        distance = abs(abstractness + instability - 1)
        rows.append({"component": name, "ca": ca, "ce": ce, "i": instability,
                     "a": abstractness, "d": distance})
    return rows


def in_pain_zone(row: dict) -> bool:
    return round(row["a"], 2) < 0.5 and round(row["i"], 2) < 0.5 and round(row["d"], 2) >= 0.5


def write_csv(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["component", "ca", "ce", "i", "a", "d"])
        for r in rows:
            writer.writerow([r["component"], r["ca"], r["ce"],
                             f"{round(r['i'], 2):.2f}", f"{round(r['a'], 2):.2f}", f"{round(r['d'], 2):.2f}"])


def write_svg(rows: list[dict], name: str, path: Path) -> None:
    """Gráfico A × I com a Main Sequence, as duas zonas e um ponto por componente."""
    size, margin = 520, 70
    width, height = size + 2 * margin + 300, size + 2 * margin

    def x(i: float) -> float:
        return margin + i * size

    def y(a: float) -> float:
        return margin + (1 - a) * size

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="Helvetica, Arial, sans-serif" font-size="12">',
           f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
           f'<text x="{margin}" y="32" font-size="17" font-weight="bold">Acoplamento de app/helpdesk: {name}</text>',
           f'<text x="{margin}" y="52" fill="#555">A (abstração) × I (instabilidade). '
           f'Distância D = |A + I − 1| até a Main Sequence.</text>',
           # zona de dor: A + I <= 0.5 (com A < 0.5, I < 0.5); zona de inutilidade: A + I >= 1.5
           f'<polygon points="{x(0)},{y(0)} {x(0.5)},{y(0)} {x(0)},{y(0.5)}" fill="#f8d7d3"/>',
           f'<polygon points="{x(1)},{y(1)} {x(0.5)},{y(1)} {x(1)},{y(0.5)}" fill="#fdecc8"/>',
           f'<text x="{x(0.02)}" y="{y(0.04)}" fill="#a33">zona de dor</text>',
           f'<text x="{x(0.79)}" y="{y(0.96)}" fill="#8a5a00">zona de inutilidade</text>',
           f'<rect x="{x(0)}" y="{y(1)}" width="{size}" height="{size}" fill="none" stroke="#333"/>']
    for tick in (0, 0.25, 0.5, 0.75, 1):
        out.append(f'<line x1="{x(tick)}" y1="{y(0)}" x2="{x(tick)}" y2="{y(0) + 5}" stroke="#333"/>')
        out.append(f'<text x="{x(tick)}" y="{y(0) + 20}" text-anchor="middle">{tick:g}</text>')
        out.append(f'<line x1="{x(0) - 5}" y1="{y(tick)}" x2="{x(0)}" y2="{y(tick)}" stroke="#333"/>')
        out.append(f'<text x="{x(0) - 9}" y="{y(tick) + 4}" text-anchor="end">{tick:g}</text>')
    out += [f'<line x1="{x(0)}" y1="{y(1)}" x2="{x(1)}" y2="{y(0)}" stroke="#2b6cb0" stroke-width="2" '
            f'stroke-dasharray="7 5"/>',
            f'<text x="{x(0.56)}" y="{y(0.48)}" fill="#2b6cb0" transform="rotate(45 {x(0.56)} {y(0.48)})">'
            f'Main Sequence (A + I = 1)</text>',
            f'<text x="{x(0.5)}" y="{y(0) + 42}" text-anchor="middle" font-weight="bold">I (instabilidade)</text>',
            f'<text x="{margin - 45}" y="{y(0.5)}" text-anchor="middle" font-weight="bold" '
            f'transform="rotate(-90 {margin - 45} {y(0.5)})">A (abstração)</text>']

    groups: dict[tuple[float, float], list[str]] = {}
    for r in rows:
        groups.setdefault((round(r["i"], 2), round(r["a"], 2)), []).append(r["component"])
    legend_y = margin + 10
    out.append(f'<text x="{x(1) + 25}" y="{legend_y}" font-weight="bold">Componentes (I, A, D)</text>')
    for number, ((i, a), names) in enumerate(sorted(groups.items()), start=1):
        pain = any(in_pain_zone(r) for r in rows if r["component"] in names)
        color = "#c53030" if pain else "#2f855a"
        out.append(f'<circle cx="{x(i)}" cy="{y(a)}" r="7" fill="{color}" fill-opacity="0.85"/>')
        out.append(f'<text x="{x(i)}" y="{y(a) + 4}" text-anchor="middle" fill="#fff" font-size="9" '
                   f'font-weight="bold">{number}</text>')
        d = abs(a + i - 1)
        for name_ in names:
            legend_y += 17
            out.append(f'<text x="{x(1) + 25}" y="{legend_y}" fill="{color}">{number}. {name_} '
                       f'({i:.2f}, {a:.2f}, {d:.2f})</text>')
    legend_y += 28
    out.append(f'<text x="{x(1) + 25}" y="{legend_y}" fill="#c53030">● na zona de dor</text>')
    out.append(f'<text x="{x(1) + 25}" y="{legend_y + 17}" fill="#2f855a">● fora da zona de dor</text>')
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("uso: python3 metrics/coupling.py <pasta app/helpdesk> <nome>")
    root, name = Path(sys.argv[1]), sys.argv[2]
    if not root.is_dir():
        sys.exit(f"pasta não encontrada: {root}")
    rows = measure(root)
    RESULTS.mkdir(parents=True, exist_ok=True)
    write_csv(rows, RESULTS / f"{name}.csv")
    write_svg(rows, name, RESULTS / f"{name}.svg")

    print(f"{'component':<28} {'ca':>3} {'ce':>3} {'i':>5} {'a':>5} {'d':>5}")
    for r in rows:
        flag = "  <- zona de dor" if in_pain_zone(r) else ""
        print(f"{r['component']:<28} {r['ca']:>3} {r['ce']:>3} {r['i']:>5.2f} {r['a']:>5.2f} {r['d']:>5.2f}{flag}")
    print(f"\ngravado: {RESULTS / (name + '.csv')} e {RESULTS / (name + '.svg')}")


if __name__ == "__main__":
    main()
