"""Line-based three-way merge (diff3), used when two collaborators changed the same file.

`base` is the version both started from, `ours` the change being saved, `theirs` what is on disk now.
Regions changed on only one side are taken from that side; regions changed differently on both sides become
a conflict, written with git-style markers so it is obvious and easy to resolve in the editor.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True, slots=True)
class MergeResult:
    text: str
    conflicts: int

    @property
    def clean(self) -> bool:
        return self.conflicts == 0


def _matches(base: list[str], other: list[str]) -> dict[int, int]:
    found: dict[int, int] = {}
    for block in SequenceMatcher(None, base, other, autojunk=False).get_matching_blocks():
        for n in range(block.size):
            found[block.a + n] = block.b + n
    return found


def _ensure_newline(lines: list[str]) -> list[str]:
    if lines and not lines[-1].endswith("\n"):
        return [*lines[:-1], lines[-1] + "\n"]
    return lines


def merge3(
    base: str, ours: str, theirs: str, *, ours_label: str = "yours", theirs_label: str = "theirs"
) -> MergeResult:
    # Compare lines regardless of line endings (a file edited in Notepad has CRLF), then keep the style
    # of the file as it is on disk.
    crlf = theirs.count("\r\n") > theirs.count("\n") / 2 if "\n" in theirs else ours.count("\r\n") > 0
    base, ours, theirs = (t.replace("\r\n", "\n") for t in (base, ours, theirs))
    result = _merge(base, ours, theirs, ours_label, theirs_label)
    if crlf:
        return MergeResult(result.text.replace("\n", "\r\n"), result.conflicts)
    return result


def _merge(base: str, ours: str, theirs: str, ours_label: str, theirs_label: str) -> MergeResult:
    if ours == theirs:
        return MergeResult(ours, 0)
    if ours == base:
        return MergeResult(theirs, 0)
    if theirs == base:
        return MergeResult(ours, 0)
    b = base.splitlines(keepends=True)
    o = ours.splitlines(keepends=True)
    t = theirs.splitlines(keepends=True)
    in_o, in_t = _matches(b, o), _matches(b, t)
    out: list[str] = []
    conflicts = 0
    i = a = c = 0
    while True:
        sync = next(
            (k for k in range(i, len(b)) if k in in_o and k in in_t and in_o[k] >= a and in_t[k] >= c),
            None,
        )
        k, ka, kc = (len(b), len(o), len(t)) if sync is None else (sync, in_o[sync], in_t[sync])
        chunk_b, chunk_o, chunk_t = b[i:k], o[a:ka], t[c:kc]
        if chunk_o == chunk_t or chunk_t == chunk_b:
            out += chunk_o
        elif chunk_o == chunk_b:
            out += chunk_t
        else:
            conflicts += 1
            if out and not out[-1].endswith("\n"):
                out[-1] += "\n"
            out += [f"<<<<<<< {ours_label}\n", *_ensure_newline(chunk_o), "=======\n"]
            out += [*_ensure_newline(chunk_t), f">>>>>>> {theirs_label}\n"]
        if sync is None:
            break
        out.append(b[k])
        i, a, c = k + 1, ka + 1, kc + 1
    return MergeResult("".join(out), conflicts)
