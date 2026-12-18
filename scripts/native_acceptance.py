"""Opt-in genuine Core MCP -> VectorCraft save/reopen/export -> PdfCraft readback."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import socket
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def detail(value):
    return value["result"] if isinstance(value, dict) and "result" in value else value


def check(report, condition, name):
    report["checks"].append({"name": name, "ok": bool(condition)})
    require(condition, name)


def initialize(client, product, report):
    initial = client.request(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "vector-asset-proof", "version": "1"},
        },
    )
    client.request("notifications/initialized", {}, notification=True)
    check(
        report,
        initial["serverInfo"]["name"] == "dcc-mcp-" + product,
        "genuine Core MCP identity: " + product,
    )
    loaded = client.call("load_skill", {"skill_name": product + "-core"})
    check(report, loaded.get("loaded") is True, "packaged Skill loaded: " + product)
    names = [tool["name"] for tool in client.tools()]

    def name(suffix):
        matches = [item for item in names if item == suffix or item.endswith("__" + suffix)]
        require(len(matches) == 1, "one typed tool is required: " + suffix)
        return matches[0]

    return name


def vector_phase(args, workspace, input_paths, steps, report):
    from native_storyboard_acceptance import McpClient

    from dcc_mcp_vectorcraft import VectorCraftMcpServer

    workspace.mkdir(mode=0o700)
    results = []
    with tempfile.TemporaryDirectory(prefix="core-registry-", dir=workspace) as registry:
        server = VectorCraftMcpServer(
            cli=str(args.vectorcraft_cli),
            workspace=workspace,
            input_paths=input_paths,
            registry_dir=registry,
            enable_gateway_failover=False,
        )
        port = None
        try:
            handle = server.start(install_atexit_hook=False)
            port = handle.port
            client = McpClient(handle.mcp_url())
            name = initialize(client, "vectorcraft", report)
            tools = detail(client.call(name("native_tools"), {}))
            native_names = {tool["name"] for tool in tools["tools"]}
            check(
                report,
                {tool for tool, _ in steps} <= native_names,
                "actual native schemas cover this phase",
            )
            for tool, arguments in steps:
                result = detail(client.call(name("native_call"), {"name": tool, "arguments": arguments}))
                check(
                    report,
                    result.get("ok") is True and result.get("outcome") == "completed",
                    "native completed: " + tool,
                )
                if "published" in result:
                    receipt = result["published"]
                    path = Path(receipt["path"])
                    check(
                        report,
                        path.parent == workspace and not path.is_symlink(),
                        "output remains in owned directory",
                    )
                    check(
                        report,
                        digest(path) == receipt["sha256"] and path.stat().st_size == receipt["bytes"],
                        "published hash/size match",
                    )
                results.append({"tool": tool, "arguments": arguments, "result": result})
            report.setdefault("vector_phases", []).append(
                {
                    "workspace": workspace.name,
                    "native_identity": server.native.server_info,
                    "input_receipts": server.input_receipts,
                    "requests": client.counter,
                    "steps": results,
                }
            )
        finally:
            server.stop()
            check(report, server.native.state == "closed", "owned native session closed")
            if port is not None:
                with socket.socket() as probe:
                    check(
                        report,
                        probe.connect_ex(("127.0.0.1", port)) != 0,
                        "owned Core listener closed",
                    )
    return results


def verify_vector_files(project, svg, png, report):
    from PIL import Image

    raw = project.read_bytes()
    decoded = gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw
    require(len(decoded) < 64 * 1024 * 1024, "native project decode exceeds this case")
    document = json.loads(decoded)
    strings = json.dumps(document)
    check(
        report,
        all(marker in strings for marker in ("background", "badge", "baseline")),
        "native JSON retains three authored object names",
    )
    report["native_project"] = {
        "compressed_gzip": raw.startswith(b"\x1f\x8b"),
        "decoded_bytes": len(decoded),
        "decoded_sha256": hashlib.sha256(decoded).hexdigest(),
    }
    svg_raw = svg.read_bytes()
    require(
        len(svg_raw) < 4 * 1024 * 1024 and b"<!DOCTYPE" not in svg_raw.upper() and b"<!ENTITY" not in svg_raw.upper(),
        "bounded standalone SVG required",
    )
    tree = ET.fromstring(svg_raw)
    check(
        report,
        tree.tag == "{http://www.w3.org/2000/svg}svg",
        "independent XML parser reads genuine SVG",
    )
    viewbox = [float(value) for value in tree.attrib["viewBox"].replace(",", " ").split()]
    check(report, viewbox == [0, 0, 320, 200], "SVG artboard geometry is 320x200")
    tags = [node.tag.rsplit("}", 1)[-1] for node in tree.iter()]
    check(
        report,
        not {"script", "foreignObject", "image"}.intersection(tags),
        "authored vector SVG contains no external image or script",
    )
    require(
        all(
            not key.endswith("href") or value.startswith("#")
            for node in tree.iter()
            for key, value in node.attrib.items()
        ),
        "SVG has an external reference",
    )
    check(
        report,
        sum(tag in {"path", "rect", "polygon", "polyline", "line"} for tag in tags) >= 3,
        "SVG retains vector geometry",
    )
    with Image.open(png) as image:
        check(
            report,
            image.format == "PNG" and image.size == (320, 200),
            "native raster geometry read independently",
        )
        rgba = image.convert("RGBA")
        samples = {
            "background": ((8, 8), (36, 120, 229, 255)),
            "badge": ((160, 100), (255, 178, 28, 255)),
            "baseline": ((80, 170), (255, 255, 255, 255)),
        }
        for label, (point, expected) in samples.items():
            actual = rgba.getpixel(point)
            check(
                report,
                max(abs(a - b) for a, b in zip(actual, expected, strict=True)) <= 2,
                "authored interior RGBA sample: " + label,
            )
        check(
            report,
            rgba.getextrema()[3] == (255, 255),
            "explicit background produces opaque raster",
        )
        report["raster"] = {
            "size": list(image.size),
            "mode": image.mode,
            "metadata_keys": sorted(image.info),
            "rgba_sha256": hashlib.sha256(rgba.tobytes()).hexdigest(),
        }
    report["color_contract"] = {
        "intent": "authored numeric RGB, opaque PNG and independent interior samples",
        "icc_assignment_verified": False,
        "ocio_verified": False,
        "scene_linear_verified": False,
        "gui_verified": False,
    }


def pdf_consumer(args, png, report):
    from dcc_mcp_pdfcraft import PdfCraftMcpServer
    from native_asset_handoff_acceptance import (
        compare_preview,
        validate_geometry,
        validate_image,
    )
    from native_storyboard_acceptance import McpClient
    from PIL import Image
    from pypdf import PdfReader

    output = args.output / "pdf-consumer"
    output.mkdir(mode=0o700)
    pdf, preview = (
        output / "vectorcraft-handoff.pdf",
        output / "vectorcraft-handoff.png",
    )
    source_sha = digest(png)
    steps = [
        {
            "tool": "doc_create",
            "args": {"from": "images", "paths": [str(png)], "dpi": 72},
        },
        {"tool": "doc_info", "args": {"doc": 1}},
        {"tool": "doc_save", "args": {"doc": 1, "path": str(pdf)}},
        {"tool": "doc_close", "args": {"doc": 1}},
    ]
    reopen = [
        {"tool": "doc_open", "args": {"path": str(pdf)}},
        {"tool": "doc_info", "args": {"doc": 1}},
        {
            "tool": "page_render",
            "args": {"doc": 1, "page": 1, "dpi": 72},
            "out": str(preview),
        },
        {"tool": "doc_close", "args": {"doc": 1}},
    ]
    with tempfile.TemporaryDirectory(prefix="pdf-registry-", dir=output) as registry:
        server = PdfCraftMcpServer(
            cli_binary=str(args.pdfcraft_cli),
            root=str(args.output),
            registry_dir=registry,
            port=0,
            gateway_port=0,
            enable_gateway_failover=False,
            enable_file_logging=False,
            enable_job_persistence=False,
            enable_telemetry=False,
            enable_checkpoint_persistence=False,
            enable_checkpoint_tools=False,
        )
        port = None
        try:
            handle = server.start(install_atexit_hook=False)
            port = handle.port
            client = McpClient(handle.mcp_url())
            name = initialize(client, "pdfcraft", report)
            batches = []
            for batch in (steps, reopen):
                result = detail(client.call(name("execute_pdfcraft_batch"), {"steps": batch}))
                check(
                    report,
                    len(result["steps"]) == len(batch),
                    "PdfCraft fresh native batch completed",
                )
                batches.append(result)
            report["pdf_consumer_batches"] = batches
        finally:
            server.stop()
            if port is not None:
                with socket.socket() as probe:
                    check(
                        report,
                        probe.connect_ex(("127.0.0.1", port)) != 0,
                        "PdfCraft Core listener closed",
                    )
    reader = PdfReader(pdf)
    check(
        report,
        len(reader.pages) == 1 and not reader.is_encrypted,
        "independent PDF reader confirms one unencrypted page",
    )
    geometry = validate_geometry(reader.pages[0], 320, 200)
    with Image.open(png) as source:
        rgba = source.convert("RGBA").tobytes()
        rgb = source.convert("RGB").tobytes()
    xobjects = reader.pages[0]["/Resources"]["/XObject"].get_object()
    require(len(xobjects) == 1, "one embedded vector-render image required")
    planes = validate_image(
        next(iter(xobjects.values())),
        {"width": 320, "height": 200, "rgb": rgb, "alpha": bytes([255]) * (320 * 200)},
    )
    with Image.open(preview) as rendered:
        require(rendered.size == (320, 200), "native PDF preview geometry differs")
        comparison = compare_preview(rendered.convert("RGBA").tobytes(), rgba, 320, 200)
    check(
        report,
        digest(png) == source_sha,
        "VectorCraft PNG unchanged after real PdfCraft consumption",
    )
    report["pdf_consumer_contract"] = {
        "geometry": geometry,
        "image_planes": planes,
        "native_white_preview": comparison,
        "full_19_png_contract_completed": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vectorcraft-cli", type=Path, required=True)
    parser.add_argument("--vectorcraft-provenance", type=Path, required=True)
    parser.add_argument("--pdfcraft-cli", type=Path, required=True)
    parser.add_argument("--pdfcraft-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    require(
        os.name == "posix",
        "this native write qualification requires descriptor-relative no-follow support",
    )
    args.vectorcraft_cli, args.pdfcraft_cli = (
        args.vectorcraft_cli.resolve(),
        args.pdfcraft_cli.resolve(),
    )
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    sys.path.insert(0, str(args.pdfcraft_source.resolve() / "scripts"))
    provenance = json.loads(args.vectorcraft_provenance.read_text(encoding="utf-8"))
    require(
        digest(args.vectorcraft_cli) == provenance["cli_sha256"],
        "audited VectorCraft CLI hash differs",
    )
    from importlib.metadata import version

    report = {
        "passed": False,
        "checks": [],
        "source_runtime": provenance,
        "transport": "actual Core MCP HTTP -> packaged Skill -> official MCP SDK -> explicit headless CLI",
        "versions": {
            name: version(name)
            for name in (
                "dcc-mcp-core",
                "dcc-mcp-vectorcraft",
                "dcc-mcp-pdfcraft",
                "mcp",
            )
        },
        "native_steps_requested": 10,
        "publisher_or_upload_performed": False,
    }
    try:
        create = args.output / "create"
        vector_phase(
            args,
            create,
            {},
            [
                (
                    "run_command",
                    {"command": "file.new", "params": {"width": 320, "height": 200}},
                ),
                (
                    "draw_shape",
                    {
                        "shape": "rectangle",
                        "x": 0,
                        "y": 0,
                        "width": 320,
                        "height": 200,
                        "fill": "#2478e5",
                        "stroke": "none",
                        "name": "background",
                    },
                ),
                (
                    "draw_shape",
                    {
                        "shape": "star",
                        "cx": 160,
                        "cy": 100,
                        "radius1": 64,
                        "radius2": 28,
                        "points": 5,
                        "fill": "#ffb21c",
                        "stroke": "none",
                        "name": "badge",
                    },
                ),
                (
                    "draw_path",
                    {
                        "d": "M24 170 L296 170",
                        "fill": "none",
                        "stroke": "#ffffff",
                        "strokeWidth": 6,
                        "name": "baseline",
                    },
                ),
                ("inspect_document", {}),
                ("save_file", {"path": "scene.vectorcraft"}),
            ],
            report,
        )
        saved = create / "scene.vectorcraft"
        before = digest(saved)
        reopen = args.output / "reopen"
        vector_phase(
            args,
            reopen,
            {"scene.vectorcraft": saved},
            [
                ("open_file", {"path": "scene.vectorcraft"}),
                ("inspect_document", {}),
                ("export", {"path": "reopened.svg", "format": "svg"}),
                ("export", {"path": "reopened.png", "format": "png", "scale": 1}),
            ],
            report,
        )
        check(
            report,
            digest(saved) == before,
            "fresh-session reopening leaves original project unchanged",
        )
        verify_vector_files(saved, reopen / "reopened.svg", reopen / "reopened.png", report)
        pdf_consumer(args, reopen / "reopened.png", report)
        report["artifacts"] = [
            {
                "path": str(path.relative_to(args.output)),
                "bytes": path.stat().st_size,
                "sha256": digest(path),
            }
            for folder in (create, reopen, args.output / "pdf-consumer")
            for path in sorted(folder.iterdir())
            if path.is_file()
        ]
        report["passed"] = True
    except BaseException as exc:
        report["error"] = {"type": type(exc).__name__, "message": str(exc)[:1500]}
        raise
    finally:
        (args.output / "native-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "checks": len(report["checks"])}))


if __name__ == "__main__":
    main()
