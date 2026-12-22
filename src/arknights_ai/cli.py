from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .config import AppConfig, Theme, load_config
from .frontend import inspect_frontend, run_frontend


def _add_config_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, help="JSON configuration file")
    parser.add_argument("--theme", choices=[theme.value for theme in Theme])
    parser.add_argument("--starts-count", type=int)
    parser.add_argument("--difficulty", type=int)
    parser.add_argument("--asset-region")
    parser.add_argument("--asset-game-version")


def _load_from_args(args: argparse.Namespace) -> AppConfig:
    overrides = {
        "theme": args.theme,
        "starts_count": args.starts_count,
        "difficulty": args.difficulty,
        "asset_region": args.asset_region,
        "asset_game_version": args.asset_game_version,
    }
    return load_config(args.config, **overrides)


def build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="arknights-ai",
        description="自研明日方舟集成战略自动控制前端与 CLI 后端",
    )
    commands = root.add_subparsers(dest="command", required=True)

    backend = commands.add_parser("backend", help="运行决策后端（JSONL stdio）")
    backend.add_argument(
        "--stdio", action="store_true", help="从 stdin 读取协议帧，向 stdout 输出协议帧"
    )
    backend.add_argument("--provider", choices=("jev", "mock"), default="jev")
    _add_config_options(backend)

    frontend = commands.add_parser("frontend", help="运行游戏侧前端执行器")
    frontend_commands = frontend.add_subparsers(dest="frontend_command", required=True)

    run = frontend_commands.add_parser("run", help="采集画面、驱动后端并执行动作")
    run.add_argument("--provider", choices=("jev", "mock"), default="jev")
    mode = run.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="启用真实鼠标键盘输入")
    mode.add_argument("--dry-run", action="store_true", help="只校验动作，不发送输入")
    run.add_argument("--max-iterations", type=int)
    _add_config_options(run)

    inspect = frontend_commands.add_parser("inspect", help="只读截屏并输出识别诊断")
    inspect.add_argument("--output", type=Path)
    inspect.add_argument("--iterations", type=int, default=1)
    inspect.add_argument("--save-images", action="store_true")
    _add_config_options(inspect)

    assets = commands.add_parser("assets", help="离线资源包管理")
    asset_commands = assets.add_subparsers(dest="assets_command", required=True)
    import_maa = asset_commands.add_parser("import-maa", help="转换本地 MAA 资源为自有版本化资源包")
    import_maa.add_argument("source", type=Path)
    import_maa.add_argument("--output", type=Path, required=True)
    import_maa.add_argument("--region", default="")
    import_maa.add_argument("--game-version", default="")
    import_maa.add_argument("--license", dest="license_name", default="")
    import_maa.add_argument("--commit", default="")

    return root


def _print_json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def execute(args: argparse.Namespace) -> int:
    if args.command == "backend":
        if not args.stdio:
            print("backend requires --stdio", file=sys.stderr)
            return 2
        from .backend import serve_stdio

        return serve_stdio(_load_from_args(args), provider=args.provider)

    if args.command == "frontend":
        config = _load_from_args(args)
        if args.frontend_command == "inspect":
            result = inspect_frontend(
                config,
                output=args.output,
                iterations=args.iterations,
                save_images=args.save_images,
            )
            _print_json(result)
            return 0
        live = bool(args.live and not args.dry_run)
        config = config.model_copy(update={"dry_run": not live})
        max_iterations = args.max_iterations
        if max_iterations is None:
            max_iterations = config.max_iterations
        result = run_frontend(
            config,
            live=live,
            provider=args.provider,
            max_iterations=max_iterations,
        )
        _print_json(result.model_dump(mode="json"))
        return 0 if result.outcome.value not in {"error"} else 1

    if args.command == "assets":
        from .assets import import_maa_resource

        result = import_maa_resource(
            args.source,
            args.output,
            region=args.region,
            game_version=args.game_version,
            license_name=args.license_name,
            commit=args.commit,
        )
        _print_json(result)
        return 0

    raise ValueError(f"unknown command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return execute(args)
    except (ValidationError, ValueError, OSError, KeyError) as exc:
        if isinstance(exc, ValidationError):
            detail = "; ".join(
                f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                for error in exc.errors(
                    include_url=False, include_input=False, include_context=False
                )
            )
        else:
            detail = str(exc)
        print(detail, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
