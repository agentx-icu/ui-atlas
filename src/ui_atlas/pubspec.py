"""Find Flutter path dependency values and their locations in a pubspec."""
from dataclasses import dataclass

import yaml
from yaml.events import AliasEvent
from yaml.nodes import MappingNode, ScalarNode
from yaml.tokens import ScalarToken


@dataclass(frozen=True)
class PathDeclaration:
    value: str
    start: int
    end: int


class PubspecLoader(yaml.BaseLoader):
    def __init__(self, text):
        super().__init__(text)
        self.aliases = {}

    def compose_node(self, parent, index):
        # The resolved node carries the anchor's span. Keep the alias's own
        # span so a path rewrite does not affect other uses of that anchor.
        if isinstance(event := self.peek_event(), AliasEvent):
            self.aliases[parent, index] = event
        return super().compose_node(parent, index)


def mapping(node):
    if isinstance(node, MappingNode):
        for key, value in node.value:
            if isinstance(key, ScalarNode):
                yield key, value


def dependency_paths(pubspec, text):
    loader = PubspecLoader(text)
    try:
        root = loader.get_single_node()
        scalars = {token.end_mark.index: token for token in yaml.scan(text, Loader=yaml.BaseLoader)
                   if isinstance(token, ScalarToken)}
    except yaml.YAMLError as exc:
        raise ValueError(f"无法读取 Flutter 配置 {pubspec}：{exc}") from exc
    finally:
        loader.dispose()

    paths = {}
    for section, packages in mapping(root):
        if section.value not in {"dependencies", "dev_dependencies", "dependency_overrides"}:
            continue
        for _, spec in mapping(packages):
            for key, value in mapping(spec):
                if key.value != "path" or not isinstance(value, ScalarNode) or not value.value:
                    continue
                token = loader.aliases.get((spec, key)) or scalars[value.end_mark.index]
                start, end = token.start_mark.index, token.end_mark.index
                paths[start] = PathDeclaration(value.value, start, end)
    return [paths[start] for start in sorted(paths)]
