"""Resolve remote sources and isolate builds from user-owned repositories."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .model import digest, now, sha_file

GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
           "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=10")}


def git(repo, *args, timeout=180, binary=False):
    result = subprocess.run(["git", "-C", str(repo), *args], env=GIT_ENV,
                            capture_output=True, text=not binary, timeout=timeout)
    if result.returncode:
        detail = result.stderr.decode(errors="replace") if binary else result.stderr
        raise ValueError(f"{repo.name}: git {args[0]} 失败：{detail.strip()}")
    return result.stdout if binary else result.stdout.strip()


def git_files(repo):
    paths = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", binary=True)
    return sorted({os.fsdecode(path) for path in paths.split(b"\0") if path})


def contained_path(root, path):
    try:
        target = path.resolve()
    except RuntimeError as exc:
        raise ValueError(f"无法解析循环符号链接：{path}") from exc
    if not target.is_relative_to(root.resolve()):
        raise ValueError(f"符号链接或输入路径越出冻结目录：{path}")
    return target


PATH_DECLARATION = re.compile(
    r"""(?m)^(?P<indent>[ \t]+path:[ \t]*)(?P<value>'(?:[^'\r\n]|'')*'|"(?:[^"\\\r\n]|\\.)*"|[^#\r\n]+?)(?P<tail>[ \t]*(?:#.*)?)$"""
)


def pubspec_files(repo, names):
    for name in names:
        path = repo / name
        if path.name in {"pubspec.yaml", "pubspec_overrides.yaml"} and path.is_file():
            yield path


def path_dependency(pubspec, value):
    value = value.strip()
    if value.startswith("'"):
        value = value[1:-1].replace("''", "'")
    elif value.startswith('"'):
        value = json.loads(value)
    return (pubspec.parent / value).resolve()


def local_dependencies(repo, names):
    for pubspec in pubspec_files(repo, names):
        for declaration in PATH_DECLARATION.finditer(pubspec.read_text()):
            dependency = path_dependency(pubspec, declaration["value"])
            if not dependency.is_relative_to(repo) and (dependency / "pubspec.yaml").is_file():
                yield dependency


def directory_files(dependency):
    ignored = {".git", ".dart_tool", "build", "Pods"}
    return sorted(str(path.relative_to(dependency)) for path in dependency.rglob("*")
                  if ignored.isdisjoint(path.relative_to(dependency).parts)
                  and (path.is_symlink() or path.is_file()))


def working_inputs(repo, visited=None, *, versioned=True):
    repo = repo.resolve()
    visited = set() if visited is None else visited
    if repo in visited:
        return {}
    visited.add(repo)
    files = {}
    names = git_files(repo) if versioned else directory_files(repo)
    # Git-ignored pub overrides can still alter Flutter resolution.
    names = sorted(set(names) | {str((repo / name).with_name("pubspec_overrides.yaml").relative_to(repo))
                                for name in names if Path(name).name == "pubspec.yaml"
                                and (repo / name).with_name("pubspec_overrides.yaml").is_file()})
    for name in names:
        path = repo / name
        contained_path(repo, path)
        if path.is_symlink():
            files[name] = ["symlink", os.readlink(path)]
        elif path.is_file():
            files[name] = [path.stat().st_mode & 0o777, sha_file(path)]
        elif path.is_dir() and (path / ".git").exists():
            files[name] = ["gitlink", git(path, "rev-parse", "HEAD"), working_inputs(path, visited)]
        else:
            files[name] = ["missing"]
    dependencies = {}
    for dependency in sorted(set(local_dependencies(repo, names))):
        revision = git(dependency, "rev-parse", "--show-toplevel") if (dependency / ".git").exists() else None
        dependencies[str(dependency)] = working_inputs(dependency, visited, versioned=revision == str(dependency))
    inputs = {"files": files, "dependencies": dependencies}
    if versioned:
        inputs["index"] = git(repo, "ls-files", "--stage", "-z", binary=True).hex()
    return inputs


def adapter_hash(adapter):
    return digest({str(path.relative_to(adapter)): sha_file(path)
                   for path in sorted(adapter.rglob("*"))
                   if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith(".")})


def lock_source(repo, mode, adapter, input_paths=()):
    if not repo.is_dir():
        raise ValueError(f"仓库不存在 {repo}")
    resolved = now()
    if mode == "worktree":
        commit = git(repo, "rev-parse", "HEAD")
        branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        inputs = working_inputs(repo)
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
    for name, identity in inputs["files"].items():
        source, target = repo / name, destination / name
        resolved = contained_path(repo, source)
        contained_path(destination, target.parent)
        if identity[0] == "missing":
            if target.is_file() or target.is_symlink():
                target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if identity[0] == "gitlink":
            target.mkdir(exist_ok=True)
            copy_worktree(source, target, identity[2])
        elif identity[0] == "symlink":
            if not source.is_symlink() or os.readlink(source) != identity[1]:
                raise ValueError(f"冻结时符号链接发生变化：{name}")
            if target.is_symlink() or target.is_file():
                target.unlink()
            link = Path(identity[1])
            if link.is_absolute() or not Path(os.path.normpath(source.parent / link)).is_relative_to(repo):
                link = Path(os.path.relpath(destination / resolved.relative_to(repo), target.parent))
            target.symlink_to(link)
        else:
            if target.is_symlink():
                target.unlink()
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
            if identity[0] == "gitlink":
                copy_dependencies(source / name, target / name, identity[2])
        for pubspec in pubspec_files(source, spec["files"]):
            rendered = target / pubspec.relative_to(source)

            def rewrite(match):
                dependency = path_dependency(pubspec, match["value"])
                frozen = locations.get(dependency)
                if frozen is None and dependency.is_relative_to(source) and (dependency / "pubspec.yaml").is_file():
                    frozen = target / dependency.relative_to(source)
                if frozen is not None and path_dependency(rendered, match["value"]) != frozen.resolve():
                    value = os.path.relpath(frozen, rendered.parent)
                    if not re.fullmatch(r"[A-Za-z0-9_./-]+", value):
                        value = "'" + value.replace("'", "''") + "'"
                    return f'{match["indent"]}{value}{match["tail"]}'
                return match[0]

            text = rendered.read_text()
            updated = PATH_DECLARATION.sub(rewrite, text)
            if updated != text:
                rendered.write_text(updated)

    copy_dependencies(repo, destination, inputs)


def verify_checkout_links(checkout):
    for name in git_files(checkout):
        path = checkout / name
        contained_path(checkout, path)
        if path.is_dir() and not path.is_symlink() and (path / ".git").exists():
            verify_checkout_links(path)


def isolated_checkout(repo, destination, record, inputs):
    # Keep updates to refs and the index inside the isolated checkout.
    verify_input_files(record)
    git(repo, "clone", "--shared", "--no-checkout", "--", str(repo), str(destination))
    if record["mode"] == "remote":
        git(destination, "remote", "set-url", "origin", git(repo, "remote", "get-url", "origin"))
    try:
        git(destination, "cat-file", "-e", f'{record["commit"]}^{{commit}}')
    except ValueError:
        if record["mode"] != "remote":
            raise
        git(destination, "fetch", "--no-tags", "origin", record["commit"])
    git(destination, "checkout", "--detach", record["commit"])
    verify_checkout_links(destination)
    if (destination / ".gitmodules").is_file():
        # Private recursive submodules frequently use HTTPS while the main repo uses SSH.
        try:
            origin = git(repo, "remote", "get-url", "origin")
        except ValueError:
            origin = ""
        rewrite = re.match(r"git@([^:/]+):([^/]+)/", origin)
        options = []
        if rewrite:
            host, organization = rewrite.groups()
            options = ["-c", f"url.git@{host}:{organization}/.insteadOf=https://{host}/{organization}/"]
        git(destination, *options, "submodule", "update", "--init", "--recursive", timeout=900)
        verify_checkout_links(destination)
    if inputs is not None:
        copy_worktree(repo, destination, inputs)
        freeze_dependencies(repo, destination, inputs)
        if digest(working_inputs(repo)) != record["working_input_sha256"]:
            raise ValueError(f"{repo.name}: 冻结期间工作树输入发生变化")
        verify_checkout_links(destination)
    verify_input_files(record)
    dependencies = git(destination, "submodule", "status", "--recursive")
    return dependencies.splitlines()
