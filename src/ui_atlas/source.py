"""Resolve remote sources and isolate builds from user-owned repositories."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .model import digest, now, sha_file
from .pubspec import dependency_paths

GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
           "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=10")}
OFFLINE_GIT = ("-c", "protocol.allow=never", "-c", "protocol.file.allow=always")
APPLE_PLATFORM_DIRS = {"ios", "macos"}


def git(repo, *args, timeout=180, binary=False):
    result = subprocess.run(["git", "-C", str(repo), *args], env=GIT_ENV,
                            capture_output=True, text=not binary, timeout=timeout)
    if result.returncode:
        detail = result.stderr.decode(errors="replace") if binary else result.stderr
        raise ValueError(f"{repo.name}: git {args[0]} 失败：{detail.strip()}")
    return result.stdout if binary else result.stdout.strip()


def git_files(repo):
    paths = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", binary=True)
    return sorted({os.fsdecode(path).rstrip("/") for path in paths.split(b"\0") if path})


def tracked_paths(repo, *command):
    paths = git(repo, *command, binary=True)
    return {os.fsdecode(path) for path in paths.split(b"\0") if path}


def gitlinks(entries):
    pins = {}
    for entry in entries.split(b"\0"):
        metadata, _, path = entry.partition(b"\t")
        if metadata.startswith(b"160000 ") and metadata.endswith(b" 0"):
            pins[os.fsdecode(path)] = metadata.split()[1].decode()
    return pins


def contained_path(root, path):
    try:
        target = path.resolve()
    except RuntimeError as exc:
        raise ValueError(f"无法解析循环符号链接：{path}") from exc
    if not target.is_relative_to(root.resolve()):
        raise ValueError(f"符号链接或输入路径越出冻结目录：{path}")
    return target


def worktree_link_target(repo, path, output):
    target = contained_path(repo, path)
    if output is not None and target.is_relative_to(output):
        raise ValueError(f"工作树链接指向图册输出目录：{path.relative_to(repo)}")
    return target


def pubspec_files(repo, names):
    for name in names:
        path = repo / name
        if path.name in {"pubspec.yaml", "pubspec_overrides.yaml"} and path.is_file():
            yield path


def path_dependency(pubspec, value):
    return (pubspec.parent / value).resolve()


def local_dependencies(repo, names):
    for pubspec in pubspec_files(repo, names):
        for declaration in dependency_paths(pubspec, pubspec.read_text(encoding="utf-8")):
            dependency = path_dependency(pubspec, declaration.value)
            if not dependency.is_relative_to(repo) and (dependency / "pubspec.yaml").is_file():
                yield dependency


def directory_entries(dependency, *, apple_root=False):
    apple_dirs = set()
    for directory, dirs, files in os.walk(dependency):
        root = Path(directory)
        ignored = {".git"}
        if root == dependency or "pubspec.yaml" in files:
            ignored.update({".dart_tool", "build"})
        if "Podfile" in files or root.name in APPLE_PLATFORM_DIRS or (apple_root and root == dependency):
            apple_dirs.add(root)
            ignored.update({"Pods", ".symlinks"})
        elif root == dependency:
            ignored.add("Pods")
        if root.name == "Flutter" and root.parent in apple_dirs:
            ignored.add("ephemeral")
        dirs[:] = [name for name in dirs if name not in ignored]
        for name in files + dirs:
            path = root / name
            if name != ".git" and (path.is_symlink() or path.is_file()):
                yield path


def directory_files(dependency, *, apple_root=False):
    return sorted(str(path.relative_to(dependency)) for path in directory_entries(dependency, apple_root=apple_root))


def working_inputs(repo, visited=None, *, versioned=True, output=None):
    repo = repo.resolve()
    visited = set() if visited is None else visited
    if repo in visited:
        return {}
    visited.add(repo)
    files = {}
    pins = {}
    if versioned:
        committed = tracked_paths(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD")
        declared = set(git_files(repo))
        names = declared | committed
        index = git(repo, "ls-files", "--stage", "-z", binary=True)
        pins = gitlinks(index)
        if output is not None:
            staged = tracked_paths(repo, "ls-files", "-z", "--cached")
            if any((repo / name).is_relative_to(output) or output.is_relative_to(repo / name)
                   for name in committed | staged):
                raise ValueError(f"输出目录与 Git 跟踪的输入重叠：{output}")
    else:
        names = set(directory_files(repo))
        declared = names.copy()
    # Git-ignored pub overrides can still alter Flutter resolution.
    names.update(str((repo / name).with_name("pubspec_overrides.yaml").relative_to(repo))
                 for name in list(names) if Path(name).name == "pubspec.yaml"
                 and (repo / name).with_name("pubspec_overrides.yaml").is_file())
    visible = set()
    replacement_dirs = set()
    for name in names:
        if output is not None and (repo / name).is_relative_to(output):
            continue
        for path in reversed(Path(name).parents):
            parent = path.as_posix()
            if parent in pins:
                break
            if (repo / path).is_symlink():
                # The link replaces the old directory, even when Git ignores it.
                visible.add(parent)
                target = worktree_link_target(repo, repo / path, output)
                if target.is_dir() and target != repo and target not in replacement_dirs:
                    replacement_dirs.add(target)
                    visible.add(target.relative_to(repo).as_posix())
                    # Keep Git's exclusions for a target already listed in the worktree.
                    if not (target / ".git").exists() and not any((repo / entry).is_relative_to(target) for entry in declared):
                        visible.update((target / child).relative_to(repo).as_posix()
                                       for child in directory_files(target, apple_root=path.name in APPLE_PLATFORM_DIRS)
                                       if output is None or not (target / child).is_relative_to(output))
                # Previously tracked descendants can live in a generated directory.
                referent = contained_path(repo, repo / name)
                if referent.is_file() and (output is None or not referent.is_relative_to(output)):
                    visible.add(referent.relative_to(repo).as_posix())
                break
        else:
            visible.add(name)
    linked_directories = {}
    for name in tuple(visible):
        path = repo / name
        if path.is_symlink():
            target = worktree_link_target(repo, path, output)
            if target.is_file():
                visible.add(target.relative_to(repo).as_posix())
            elif target.is_dir():
                linked_directories.setdefault(target, []).append(name)
    directories = {parent for name in visible for parent in Path(name).parents}
    for target, names in linked_directories.items():
        relative = target.relative_to(repo)
        apple_root = target.name in APPLE_PLATFORM_DIRS or any(Path(name).name in APPLE_PLATFORM_DIRS for name in names)
        entries = (path.relative_to(repo) for path in directory_entries(target, apple_root=apple_root))
        missing = next((path for path in entries if path.name != ".DS_Store" and path.as_posix() not in visible), None)
        if missing is not None or (relative not in directories and relative.as_posix() not in visible):
            raise ValueError(f"工作树目录链接指向未纳入冻结的输入：{names[0]} → {missing or relative}")
    names = sorted(visible)
    for name in names:
        path = repo / name
        contained_path(repo, path)
        if path.is_symlink():
            files[name] = ["symlink", os.readlink(path)]
        elif path.is_file():
            files[name] = [path.stat().st_mode & 0o777, sha_file(path)]
        elif path.is_dir() and (path / ".git").exists():
            files[name] = ["gitlink", git(path, "rev-parse", "HEAD"), working_inputs(path, visited)]
        elif name in pins and path.is_dir():
            files[name] = ["gitlink", pins[name], None]
        elif path.is_dir():
            files[name] = ["directory"]
        else:
            files[name] = ["missing"]
    dependencies = {}
    for dependency in sorted(set(local_dependencies(repo, names))):
        revision = git(dependency, "rev-parse", "--show-toplevel") if (dependency / ".git").exists() else None
        dependencies[str(dependency)] = working_inputs(dependency, visited, versioned=revision == str(dependency))
    inputs = {"files": files, "dependencies": dependencies}
    if versioned:
        inputs["index"] = index.hex()
    return inputs


def adapter_hash(adapter):
    return digest({str(path.relative_to(adapter)): sha_file(path)
                   for path in sorted(adapter.rglob("*"))
                   if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith(".")})


def lock_source(repo, mode, adapter, input_paths=(), *, output=None):
    if not repo.is_dir():
        raise ValueError(f"仓库不存在 {repo}")
    resolved = now()
    ignored_output = None
    if mode == "worktree":
        commit = git(repo, "rev-parse", "HEAD")
        branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        if output is not None and (candidate := Path(output).resolve()).is_relative_to(repo.resolve()):
            if candidate == repo.resolve() or candidate.is_relative_to(repo.resolve() / ".git"):
                raise ValueError(f"工作树模式须使用独立输出目录：{candidate}")
            ignored_output = candidate
        inputs = working_inputs(repo, output=ignored_output)
    elif mode == "offline":
        branch = git(repo, "symbolic-ref", "refs/remotes/origin/HEAD")
        commit = git(repo, "rev-parse", branch)
        inputs = None
    else:
        remote = git(repo, "ls-remote", "--symref", "origin", "HEAD", timeout=60)
        lines = remote.splitlines()
        branch = next((line.split()[1] for line in lines if line.startswith("ref: refs/heads/")), None)
        commit = next((line.split()[0] for line in lines if re.fullmatch(r"[a-f0-9]{40}\s+HEAD", line)), None)
        if not commit or not branch:
            raise ValueError(f"{repo.name}: 无法解析 origin 的默认分支及提交")
        inputs = None
    external, targets, modes = {}, {}, {}
    for path in input_paths:
        original = Path(path).absolute()
        target = original.resolve(strict=True)
        if not target.is_file():
            raise ValueError(f"构建输入不是普通文件：{original}")
        targets[str(original)] = str(target)
        modes[str(original)] = target.stat().st_mode & 0o777
        external[str(original)] = sha_file(target)
    record = dict(mode=mode, commit=commit, branch=branch, resolved_at=resolved,
                  adapter_sha256=adapter_hash(adapter), dependency_files=external)
    if external:
        record.update(dependency_file_targets=targets, dependency_file_modes=modes)
        verify_input_files(record)
    if inputs is not None:
        record["working_input_sha256"] = digest(inputs)
    if ignored_output is not None:
        record["working_output"] = str(ignored_output)
    record["fingerprint"] = digest({key: value for key, value in record.items() if key != "resolved_at"})
    return record, inputs


def verify_input_files(record, copies=None):
    for original, expected in record.get("dependency_files", {}).items():
        message = f"已锁定的构建输入发生变化：{original}"
        value = original if copies is None else copies.get(original)
        if value is None:
            raise ValueError(message)
        path = Path(value)
        target = path.resolve()
        canonical = record.get("dependency_file_targets", {}).get(original, original) if copies is None else value
        mode = record.get("dependency_file_modes", {}).get(original)
        if mode is not None and copies is not None:
            mode &= 0o555
        if (str(target) != canonical or not target.is_file()
                or (mode is not None and target.stat().st_mode & 0o777 != mode)
                or sha_file(target) != expected):
            raise ValueError(message)


def snapshot_input_files(record, directory):
    verify_input_files(record)
    copies = {}
    for original in record.get("dependency_files", {}):
        source = Path(record.get("dependency_file_targets", {}).get(original, original))
        target = directory / digest(original) / Path(original).name
        target.parent.mkdir(parents=True, exist_ok=False)
        shutil.copy2(source, target)
        target.chmod(target.stat().st_mode & 0o555)
        copies[original] = str(target.resolve())
    verify_input_files(record, copies)
    verify_input_files(record)
    return copies


def copy_worktree(repo, destination, inputs):
    repo = repo.resolve()
    in_git = (destination / ".git").exists()
    base_pins = gitlinks(git(destination, "ls-files", "--stage", "-z", binary=True)) if in_git else {}
    staged_pins = gitlinks(bytes.fromhex(inputs.get("index", "")))
    for name, identity in inputs["files"].items():
        source, target = repo / name, destination / name
        resolved = contained_path(repo, source)
        contained_path(destination, target.parent)
        if name in base_pins and (name not in staged_pins or identity[0] != "gitlink"):
            git(destination, "update-index", "--force-remove", "--", name)
        if identity[0] == "missing":
            if target.is_file() or target.is_symlink():
                target.unlink()
            elif name in base_pins and target.is_dir():
                shutil.rmtree(target)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if identity[0] == "directory":
            if target.is_symlink() or target.is_file():
                target.unlink()
            target.mkdir(exist_ok=True)
        elif identity[0] == "gitlink":
            _, commit, child = identity
            if child is not None or name not in base_pins:
                if target.is_symlink() or target.is_file():
                    target.unlink()
                elif target.is_dir():
                    shutil.rmtree(target)
            if child is not None:
                clone_cached_submodule(source, target, commit)
                copy_worktree(source, target, child)
            if in_git and name in staged_pins and base_pins.get(name) != commit:
                # Product bootstraps use the private index for recursive submodule updates.
                git(destination, "update-index", "--add", "--replace", "--cacheinfo", f"160000,{commit},{name}")
        elif identity[0] == "symlink":
            if not source.is_symlink() or os.readlink(source) != identity[1]:
                raise ValueError(f"冻结时符号链接发生变化：{name}")
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)
            link = Path(identity[1])
            if link.is_absolute() or Path(os.path.normpath(source.parent / link)) != resolved:
                link = Path(os.path.relpath(destination / resolved.relative_to(repo), target.parent))
            target.symlink_to(link)
        else:
            if target.is_symlink():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)
            shutil.copy2(source, target)
            if (target.stat().st_mode & 0o777) != identity[0] or sha_file(target) != identity[1]:
                raise ValueError(f"冻结时工作树文件变化：{name}")


def freeze_dependencies(repo, destination, inputs):
    repo = repo.resolve()
    locations = {repo.resolve(): destination}
    dep_root = destination.parent / "path-dependencies"

    def copy_dependencies(source, target, spec):
        for name, info in spec.get("dependencies", {}).items():
            dependency = Path(name)
            if dependency not in locations:
                locations[dependency] = dep_root / digest(name)[:16]
            frozen = locations[dependency]
            if not info or frozen.exists():
                continue
            frozen.mkdir(parents=True, exist_ok=True)
            copy_worktree(dependency, frozen, info)
            copy_dependencies(dependency, frozen, info)
        for name, identity in spec["files"].items():
            if identity[0] == "gitlink" and identity[2] is not None:
                copy_dependencies(source / name, target / name, identity[2])
        for pubspec in pubspec_files(source, spec["files"]):
            rendered = target / pubspec.relative_to(source)
            text = rendered.read_text(encoding="utf-8")
            updated = text
            for declaration in reversed(dependency_paths(pubspec, text)):
                dependency = path_dependency(pubspec, declaration.value)
                frozen = locations.get(dependency)
                if frozen is None and dependency.is_relative_to(source) and (dependency / "pubspec.yaml").is_file():
                    frozen = target / dependency.relative_to(source)
                if frozen is not None and path_dependency(rendered, declaration.value) != frozen.resolve():
                    value = os.path.relpath(frozen, rendered.parent)
                    if not re.fullmatch(r"[A-Za-z0-9_./-]+", value):
                        value = json.dumps(value, ensure_ascii=False)
                    start, end = declaration.start, declaration.end
                    line_breaks = re.search(r"(?:\n[ \t]*)+$", text[start:end])
                    if line_breaks:
                        value += line_breaks[0]
                    updated = updated[:start] + value + updated[end:]
            if updated != text:
                rendered.write_text(updated, encoding="utf-8")

    copy_dependencies(repo, destination, inputs)


def verify_checkout_links(checkout):
    for name in git_files(checkout):
        path = checkout / name
        contained_path(checkout, path)
        if path.is_dir() and not path.is_symlink() and (path / ".git").exists():
            verify_checkout_links(path)


def upstream_origin(repo):
    try:
        origin = git(repo, "remote", "get-url", "origin")
    except ValueError:
        return None
    if origin and not origin.startswith(("/", "~")) and ":" not in origin.partition("/")[0]:
        return str((repo / origin).resolve())
    return origin


def clone_cached_submodule(source, target, commit):
    if not (source / ".git").exists():
        raise ValueError(f"缺少已初始化的子模块：{source}")
    git(source, *OFFLINE_GIT, "clone", "--shared", "--no-checkout", "--", str(source), str(target))
    if origin := upstream_origin(source):
        git(target, "remote", "set-url", "origin", origin)
    try:
        git(target, *OFFLINE_GIT, "checkout", "--detach", commit)
    except ValueError as exc:
        raise ValueError(f"本地缓存缺少已锁定的子模块提交：{source} · {commit}") from exc


def checkout_cached_submodules(repo, checkout):
    entries = git(checkout, "ls-files", "--stage", "-z", binary=True)
    for name, commit in gitlinks(entries).items():
        source, target = repo / name, checkout / name
        contained_path(repo, source)
        contained_path(checkout, target)
        git(checkout, *OFFLINE_GIT, "submodule", "init", "--", name)
        clone_cached_submodule(source, target, commit)
        verify_checkout_links(target)
        checkout_cached_submodules(source, target)


def isolated_checkout(repo, destination, record, inputs):
    # Keep updates to refs and the index inside the isolated checkout.
    verify_input_files(record)
    offline = OFFLINE_GIT if record["mode"] == "offline" else ()
    git(repo, *offline, "clone", "--shared", "--no-checkout", "--", str(repo), str(destination))
    origin = upstream_origin(repo)
    if origin:
        git(destination, "remote", "set-url", "origin", origin)
    try:
        git(destination, *offline, "cat-file", "-e", f'{record["commit"]}^{{commit}}')
    except ValueError:
        if record["mode"] != "remote":
            raise
        git(destination, "fetch", "--no-tags", "origin", record["commit"])
    git(destination, *offline, "checkout", "--detach", record["commit"])
    if inputs is not None:
        copy_worktree(repo, destination, inputs)
    verify_checkout_links(destination)
    if offline:
        checkout_cached_submodules(repo, destination)
    elif (destination / ".gitmodules").is_file():
        # Private recursive submodules frequently use HTTPS while the main repo uses SSH.
        rewrite = re.match(r"git@([^:/]+):([^/]+)/", origin or "")
        options = []
        if rewrite:
            host, organization = rewrite.groups()
            options = ["-c", f"url.git@{host}:{organization}/.insteadOf=https://{host}/{organization}/"]
        git(destination, *options, "submodule", "update", "--init", "--recursive", timeout=900)
        verify_checkout_links(destination)
    if inputs is not None:
        freeze_dependencies(repo, destination, inputs)
        output = Path(record["working_output"]) if "working_output" in record else None
        if digest(working_inputs(repo, output=output)) != record["working_input_sha256"]:
            raise ValueError(f"{repo.name}: 冻结期间工作树输入发生变化")
        verify_checkout_links(destination)
    verify_input_files(record)
    dependencies = git(destination, "submodule", "status", "--recursive")
    return dependencies.splitlines()
