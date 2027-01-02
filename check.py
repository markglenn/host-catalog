#!/usr/bin/env python3
"""Checks the apps. Needs Python with PyYAML, and Docker with Compose.

    ./check.py                 every app
    ./check.py gitea memos     only these
    ./check.py --offline       without asking registries for the images
"""

import json
import os
import re
import struct
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

APPS = Path(__file__).resolve().parent / "apps"
# The images that were fine, which aren't looked up again. GitHub starts without it
CHECKED = APPS.parent / ".checked-images.json"
PLATFORMS = {"linux/amd64", "linux/arm64"}
VARIABLES = {
    "APP_BIND": "127.0.0.1",
    "APP_PORT": "3000",
    "APP_TIMEZONE": "Etc/UTC",
    "APP_UID": "1000",
    "APP_GID": "1000",
    "APP_PASSWORD": "password",
    "APP_SECRET": "secret",
}
KEYS = {
    "id", "name", "version", "tagline", "description", "website", "setup_url", "changes_url",
    "port", "note", "login", "environment", "screenshots", "categories",
    "major_steps", "requires_homeyard", "folders", "logo", "host_network", "gpu",
}  # fmt: skip
# Homeyard has its own drawing for these
DRAWN = {"gitea", "immich", "uptime-kuma"}
# These give an app control of the machine, or let it out of its container
REFUSED = [
    "build", "privileged", "cap_add", "devices", "network_mode", "pid", "ipc", "userns_mode",
    "security_opt", "env_file", "extends", "container_name", "volumes_from", "cgroup_parent",
]  # fmt: skip
# What the owner of the catalog allows an app anyway, with the folders of the machine it can use
ALLOWED = {
    "homeassistant": {"privileged", "network_mode", "/run/dbus"},
}


def webp_size(data):
    kind = data[12:16]
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    if kind == b"VP8 ":
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if kind == b"VP8L":
        bits = struct.unpack("<I", data[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X":
        return tuple(int.from_bytes(data[i : i + 3], "little") + 1 for i in (24, 27))
    return None


def check_manifest(app, path):
    if not isinstance(app, dict):
        yield "app.yml isn't a map"
        return
    if app.get("id") != path.name or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", path.name):
        yield "id must be lowercase letters, digits and dashes, and match the folder"
    for key in ["name", "version", "tagline", "description", "website", "changes_url"]:
        if not isinstance(app.get(key), str) or not app[key]:
            yield f"{key} must be a text, in quotes if it is a number"
    if "logo" not in app and path.name not in DRAWN:
        yield "needs a logo"
    for key in ["website", "changes_url", "setup_url", "logo"]:
        if key in app and not str(app[key]).startswith("https://"):
            yield f"{key} must start with https://"
    if not isinstance(app.get("port"), int) or not 1024 <= app["port"] <= 65535:
        yield "port must be from 1024 to 65535"
    if unknown := app.keys() - KEYS:
        yield f"unknown: {', '.join(sorted(unknown))}"
    if "requires_homeyard" in app and not re.fullmatch(r"\d+\.\d+\.\d+", str(app["requires_homeyard"])):
        yield 'requires_homeyard must be a version, such as "0.2.0"'

    if "gpu" in app and (not isinstance(app["gpu"], str) or not app["gpu"]):
        yield "gpu must be a text that says what the app uses a graphics card for"

    screenshots = app.get("screenshots") or []
    if not screenshots:
        yield "needs at least one screenshot"
    for screenshot in screenshots:
        file = path / str(screenshot.get("file"))
        if not re.fullmatch(r"[\w-]+\.webp", file.name) or not file.is_file():
            yield f"{file.name} must be a .webp file next to app.yml"
            continue
        if not screenshot.get("text"):
            yield f"{file.name} needs a text that says what it shows"
        if file.stat().st_size > 300_000:
            yield f"{file.name} is larger than 300 KB"
        if webp_size(file.read_bytes()) != (1280, 800):
            yield f"{file.name} must be 1280 by 800"

    listed = {"app.yml", "docker-compose.yml", "CREDITS.md"} | {s.get("file") for s in screenshots}
    if extra := {file.name for file in path.iterdir()} - listed:
        yield f"files that nothing uses: {', '.join(sorted(extra))}"


# Those that Homeyard makes for the user, and "files" for the folder that they are in
STANDARD_FOLDERS = ["files", "photos", "movies", "shows", "music", "documents"]


def check_folders(folders, server):
    """The folders that users can pick, which the volume in the Compose file is for until then."""
    if not isinstance(folders, list):
        yield "folders must be a list"
        return
    volumes = {}
    for volume in server.get("volumes") or []:
        if isinstance(volume, dict):
            volumes[volume.get("target")] = volume.get("source")
        else:
            volumes[volume.split(":")[1]] = volume.split(":")[0]
    seen = set()
    for folder in folders:
        path = folder.get("path") if isinstance(folder, dict) else None
        if not isinstance(path, str) or not re.fullmatch(r"(/[\w.-]+)+", path):
            yield "each of the folders must have a path, such as /data"
            continue
        if path in seen:
            yield f"the folder {path} is there twice"
        seen.add(path)
        if not isinstance(folder.get("description"), str):
            yield f"the folder {path} needs a description"
        if unknown := folder.keys() - {"path", "description", "data", "read_only", "standard"}:
            yield f"the folder {path} has unknown: {', '.join(sorted(unknown))}"
        for key in ["data", "read_only"]:
            if not isinstance(folder.get(key, False), bool):
                yield f"{key} of the folder {path} must be true or false"
        if "standard" in folder and folder["standard"] not in STANDARD_FOLDERS:
            yield f"standard of the folder {path} must be one of: {', '.join(STANDARD_FOLDERS)}"
        if folder.get("data") and folder.get("read_only"):
            yield f"the folder {path} can't be read_only, as the app keeps its data there"
        # Without data, picking a folder later would leave files behind in the volume
        if (path in volumes) != (folder.get("data") is True):
            yield f"the folder {path} must have data: true and a named volume of server, or neither"


def check_service(name, service, allowed):
    for key in REFUSED:
        if key in service and key not in allowed:
            yield f"{name} can't use {key}"
    image = service.get("image", "")
    tag = image.rsplit("/", 1)[-1].partition(":")[2]
    if not re.search(r"\d", tag):
        yield f"{name} needs an image with the tag of a version, and not {image}"
    if service.get("restart") != "unless-stopped":
        yield f"{name} needs restart: unless-stopped"
    if not (service.get("labels") or {}).get("homeyard.name"):
        yield f"{name} needs the label homeyard.name"
    for port in service.get("ports") or []:
        if not str(port).startswith("${APP_BIND}:"):
            yield f"{name} must open its ports on ${{APP_BIND}}"
    for volume in service.get("volumes") or []:
        source = volume.get("source", "") if isinstance(volume, dict) else volume.split(":")[0]
        if source not in allowed and not re.fullmatch(r"[a-z0-9][\w-]*", source):
            yield f"{name} must keep its data in a named volume, and not in {source}"


def check_compose(path, app):
    file = path / "docker-compose.yml"
    if not file.is_file():
        yield "has no docker-compose.yml"
        return
    services = (yaml.safe_load(file.read_text()) or {}).get("services") or {}
    if "server" not in services:
        yield "needs a service named server, which is the one that is opened"
    allowed = ALLOWED.get(path.name, set())
    ports = [str(port) for port in services.get("server", {}).get("ports") or []]
    # Docker can't publish ports of an app that uses the network of the machine
    on_host = "network_mode" in allowed and services.get("server", {}).get("network_mode") == "host"
    if not on_host and not any(port.startswith("${APP_BIND}:${APP_PORT}:") for port in ports):
        yield "server must have the port ${APP_BIND}:${APP_PORT}:…"
    if (app.get("host_network") is True) != on_host:
        yield "host_network must be true when server has network_mode: host, and not be there otherwise"
    # Docker doesn't know the ports of such an app, so Homeyard needs it to open the app
    labels = services.get("server", {}).get("labels") or {}
    if on_host and str(labels.get("homeyard.web_port")) != str(app.get("port")):
        yield "the label homeyard.web_port of server must be the port in app.yml"
    yield from check_folders(app.get("folders") or [], services.get("server", {}))
    # The store uses the one in app.yml, and the home screen that of the container
    if (services.get("server", {}).get("labels") or {}).get("homeyard.logo") != app.get("logo"):
        yield "the label homeyard.logo of server must be the logo in app.yml"
    for name, service in services.items():
        yield from check_service(name, service, allowed)

    # Only with these variables, so others are seen as missing
    env = {key: os.environ[key] for key in ["PATH", "HOME"] if key in os.environ}
    result = subprocess.run(
        ["docker", "compose", "--project-name", "check", "--file", file, "config", "--quiet"],
        env=env | VARIABLES, capture_output=True, text=True,
    )  # fmt: skip
    if result.returncode or "is not set" in result.stderr:
        yield f"Compose says: {result.stderr.strip()}"


def registry(image):
    """Docker Hub is the one that isn't named."""
    first = image.split("/")[0]
    return first if "/" in image and re.search(r"[.:]", first) else "Docker Hub"


def check_image(image, limited):
    """What is wrong with an image, or None when its registry doesn't answer any more."""
    if registry(image) in limited:
        return None
    command = ["docker", "buildx", "imagetools", "inspect", image, "--format", "{{json .Manifest}}"]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        if re.search(r"429 |too ?many ?requests", result.stderr, re.IGNORECASE):
            limited.add(registry(image))
            return None
        return [f"{image} can't be found: {result.stderr.strip()}"]
    platforms = {
        f"{m['platform']['os']}/{m['platform']['architecture']}"
        for m in json.loads(result.stdout).get("manifests", [])
    }
    if missing := PLATFORMS - platforms:
        return [f"{image} isn't there for {', '.join(sorted(missing))}"]
    return []


def check_images(images, pool):
    """Each image once, and not those that were fine before, as registries limit how many."""
    try:
        known = set(json.loads(CHECKED.read_text()))
    except (OSError, ValueError):
        known = set()
    new = sorted(images - known)
    limited = set()
    found = dict(zip(new, pool.map(lambda image: check_image(image, limited), new)))
    if fine := {image for image, problems in found.items() if problems == []}:
        CHECKED.write_text(json.dumps(sorted(known | fine), indent=2) + "\n")
    return found, limited


def check_logo(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as answer:
            kind = answer.headers.get_content_type()
        if not kind.startswith("image/"):
            yield f"the logo is {kind}, and not an image"
    except OSError as error:
        yield f"the logo can't be downloaded: {error}"


def check(path, offline):
    """The problems of an app, and the images to look up when it has none."""
    try:
        app = yaml.safe_load((path / "app.yml").read_text())
        problems = list(check_manifest(app, path))
        problems += check_compose(path, app)
        if offline or problems:
            return problems, set()
        services = yaml.safe_load((path / "docker-compose.yml").read_text())["services"]
        images = {service["image"] for service in services.values()}
        return list(check_logo(app["logo"])) if "logo" in app else [], images
    except (OSError, yaml.YAMLError, AttributeError, TypeError) as error:
        return [str(error)], set()


def main():
    args = sys.argv[1:]
    offline = "--offline" in args
    names = [arg for arg in args if not arg.startswith("-")]
    paths = [APPS / name for name in names] or sorted(p for p in APPS.iterdir() if p.is_dir())

    with ThreadPoolExecutor(4) as pool:
        results = list(zip(paths, pool.map(lambda path: check(path, offline), paths)))
        images = set().union(*(images for _path, (_problems, images) in results))
        found, limited = check_images(images, pool)

    failed = False
    for path, (problems, images) in results:
        problems = problems + [p for image in sorted(images) for p in found.get(image) or []]
        unknown = [image for image in sorted(images) if image in found and found[image] is None]
        print(f"{'FAILED' if problems else 'unsure' if unknown else 'ok':7}{path.name}")
        for problem in problems:
            print(f"         {problem}")
        for image in unknown:
            print(f"         {image} wasn't looked up")
        failed = failed or bool(problems or unknown)
    for name in sorted(limited):
        print(f"{name} gets too many requests from here. Nothing is known to be wrong with the")
        print("images that weren't looked up. Try again in an hour, or sign in with docker login")
    if yaml.safe_load((APPS.parent / "catalog.yml").read_text()) != {"format": 1}:
        sys.exit("catalog.yml must have format: 1")
    sys.exit(failed)


main()
