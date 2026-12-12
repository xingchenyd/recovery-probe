"""Console entry points for benchmark, trace analysis, verification and local UI."""
import argparse
import json
import sys
from pathlib import Path

from .bench import run_benchmark
from .diagnose import diagnose, regression_cases


def load(path):
    return Path(path).read_text(encoding="utf-8-sig")


def export(folder, files):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError(f"目录已有文件，改用新目录以保留旧结果 {folder}")
    for name, content in files.items():
        body = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        (folder / name).write_text(body, encoding="utf-8")


def print_analysis(report):
    if report["pair_count"] == 0:
        print("样本中没有可检验的冲突。请核对是否包含独有追踪号，当前结果无法证明恢复可靠。")
    print("样本", report["sample_count"], "冲突对", report["pair_count"],
          "无候选字段可区分", report["unresolved"])
    print("可区分部分的最低成本字段", ", ".join(report["minimum_fields"]) or "无",
          "成本", report["minimum_cost"])


def files_for(records, analysis):
    return {"observations.json": records, "diagnosis.json": analysis,
            "regression.json": regression_cases(records, analysis)}


def main(argv=None):
    cli = argparse.ArgumentParser(description="Recovery Probe · 业务操作恢复与证据诊断")
    subs = cli.add_subparsers(dest="command", required=True)
    run = subs.add_parser("bench", help="执行 SQLite 恢复对照")
    run.add_argument("--out", type=Path, help="把结果与离线交互报告写入空目录")
    run.add_argument("--databases", type=Path, help="可选，保留隔离的实验数据库")
    analyze = subs.add_parser("analyze", help="检查自定义 JSON 观察集")
    analyze.add_argument("observations", type=Path)
    analyze.add_argument("--costs", type=Path)
    analyze.add_argument("--out", type=Path)
    analyze.add_argument("--strict", action="store_true", help="存在不可区分对时退出码为 2")
    verify = subs.add_parser("verify", help="重跑 SQLite 实验，核对已冻结的输出")
    verify.add_argument("directory", type=Path)
    serve = subs.add_parser("serve", help="在本机启动交互实验")
    serve.add_argument("--port", type=int, default=8841)
    args = cli.parse_args(argv)
    if args.command == "serve":
        from .web import serve_local
        serve_local(args.port)
        return 0
    if args.command == "analyze":
        records = json.loads(load(args.observations))
        costs = json.loads(load(args.costs)) if args.costs else None
        analysis = diagnose(records, costs)
        print_analysis(analysis)
        if args.out:
            export(args.out, files_for(records, analysis))
        return 2 if args.strict and not analysis["complete"] else 0
    data = run_benchmark(getattr(args, "databases", None))
    files = files_for(data["observations"], data["diagnosis"])
    files["results.json"] = data
    if args.command == "verify":
        different = [name for name, result in files.items()
                     if result != json.loads(load(args.directory / name))]
        if different:
            raise ValueError("重放结果不同 " + ", ".join(different))
        print(f"重放一致，已核对 {len(data['results'])} 组结果、观察集、诊断和冲突用例")
        return 0
    for row in data["summary"]:
        print(f"{row['strategy']:>9}  自动完成 {row['passed']:2d}/{row['total']}  "
              f"重复 {row['duplicate']}  漏办 {row['missed']}  人工 {row['review']}")
    print_analysis(data["diagnosis"])
    if args.out:
        from .web import render
        export(args.out, {**files, "index.html": render(data)})
        print(args.out / "index.html")
    return 0


def entry():
    try:
        return main()
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(entry())
