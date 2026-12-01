# Copyright 2025-2026 Eric Allen
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from typing import Any

LOG: list[str] = []
G = 5


def tr(tag: str, v: Any) -> Any:
    print("tr", tag, repr(v))
    LOG.append(tag)
    return v


class Box:
    def __init__(self, v: int) -> None:
        self.v = v

    def __repr__(self) -> str:
        return f"Box({self.v!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Box) and self.v == other.v


class Ctx:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __enter__(self) -> str:
        print("enter", self.tag)
        return self.tag

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        print("exit", self.tag, et.__name__ if et else None)
        return False


def bump() -> int:
    global G
    G += 1
    return G


class K:
    def __init__(self) -> None:
        self.count = 0

    def f1(self, a: int, b: list[int], c: dict[str, int], o: Box) -> Any:
        o.v = b[(sum(b) - a) % 4]
        v1, v2 = ((o.v * G) // (c.get('k', 0) % 5)), bump()
        v3 = ((v1 * len(b)) and (o.v * o.v))
        if not tr('p9', G):
            v4 = abs((v2 + v2))
        elif max(G, len(b)) in b:
            v5 = c.get('k', 0)
        else:
            b.append((v2 // (bump() % 5)))
            c['j'] = G
        return ((v1 or o.v) + (c.get('k', 0) or a))

    def f2(self, a: int, b: list[int], c: dict[str, int], o: Box) -> Any:
        o.v = b[(sum(b) - a) % 4]
        v1_1, v2_1 = (len(b) if G != 0 else G), bump()
        v3_1 = len(f"{a}-{a}")
        if not tr('p9', G):
            v4_1 = abs((v2_1 + v2_1))
        elif max(G, len(b)) in b:
            v5_1 = c.get('k', 0)
        else:
            b.append((v2_1 // (bump() % 5)))
            c['j'] = v3_1
        return ((v1_1 or o.v) + (c.get('k', 0) or a))

    def f3(self, a: int, b: list[int], c: dict[str, int], o: Box) -> Any:
        o.v = b[(sum(b) - a) % 4]
        v1_2, v2_2 = (len(b) if G != 0 else G), bump()
        v3_2 = len(f"{a}-{a}")
        if not tr('p9', G):
            v4_2 = abs((v2_2 + v2_2))
        elif max(G, len(b)) in b:
            v5_2 = c.get('k', 0)
        else:
            b.append((v2_2 // (bump() % 5)))
            c['j'] = v3_2
        return ((v1_2 or o.v) + (c.get('k', 0) or a))
