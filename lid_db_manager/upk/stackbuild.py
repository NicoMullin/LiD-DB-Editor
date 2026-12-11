"""Several mods' changes to one package, made in one pass.

Saving a mod list used to lay each mod's change on the package the one before
it had packed back up. Every mod paid for the whole round trip: decode the
package's tables (pure-Python LZO), read all 173,000 entries of BrgGame.upk's
export table - twice, once before its change and once after - change its few
functions, and pack everything up again for the next mod. A byte edit searched
the package from its first chunk, decoding as it went, and then added a whole
new copy of the chunk it changed to the end of the file. With a dozen mods on
BrgGame.upk that was minutes of the same work done over and over.

Here the package is decoded once: its tables, then only the chunks some mod
needs, each at most once. Every change goes into that one buffer, in the same
order and by the same rules as before - package patches first, in load order,
then the byte edits - and the result is packed once at the end. A chunk no mod
changed is copied across exactly as the game shipped it; a changed one is
written as a run of literals, as before.

What comes out decodes to the very same package the old chain produced. Its
file is laid out more tidily (no abandoned chunk copies left behind by byte
edits), so it is smaller, and its bytes are not those of the old chain's file.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Callable

from . import apply as A
from . import bytepatch
from . import package as P
from . import texture2d as T2

Report = Callable[[str, float], None]   # (what is happening, 0.0-1.0 of this package)


class Workspace:
    """One compressed package, decoded only as far as the work needs.

    ``flat`` is the package as one uncompressed buffer. Chunks nobody has asked
    for are zeros in it, which is safe because they are copied across from the
    original file untouched when it is packed - and nothing writes into a chunk
    without having decoded it first: a patch only writes where its own objects
    are (decoded before it runs), into the tables (decoded up front) and past
    the end (the last chunk is decoded first).
    """

    def __init__(self, raw: bytes):
        self.raw = raw
        decoder = P.PartlyDecoded(raw)          # header and tables; raises if not compressed
        self.summary = decoder.summary
        self.chunks = self.summary.chunks
        self.method = decoder.method
        self.flat: bytearray = decoder.flat
        self.decoded: set[int] = set(decoder.decoded)
        # Each decoded chunk as the game shipped it: what a chunk is compared
        # with to decide whether it changed, and where a stock function body is
        # read from when two mods change the same one (scriptmerge).
        self.stock: dict[int, bytes] = {
            n: bytes(self.flat[self._start(n):self._start(n) + self.chunks[n].uncompressed_size])
            for n in self.decoded
        }
        front = decoder.package()
        self.names, self.imports, self.exports = front.names, front.imports, front.exports
        # Where every object sat in the game's own package, before any change.
        self.stock_places = [(e.serial_offset, e.serial_size) for e in self.exports]
        self.changed = False

    # -- decoding -------------------------------------------------------------

    def _start(self, number: int) -> int:
        return self.chunks[number].uncompressed_offset

    def _end(self, number: int) -> int:
        """Where a chunk's bytes stop - for the last one, wherever the buffer does."""
        if number == len(self.chunks) - 1:
            return len(self.flat)
        chunk = self.chunks[number]
        return chunk.uncompressed_offset + chunk.uncompressed_size

    def _decode(self, number: int) -> None:
        if number in self.decoded:
            return
        chunk = self.chunks[number]
        body = P.decompress_chunk(self.raw, chunk, self.method)
        start = chunk.uncompressed_offset
        self.flat[start:start + chunk.uncompressed_size] = body
        self.stock[number] = body
        self.decoded.add(number)

    def need(self, start: int, size: int) -> None:
        """Decode every chunk holding any of ``size`` bytes from ``start``."""
        end = start + max(size, 1)
        for number, chunk in enumerate(self.chunks):
            chunk_end = chunk.uncompressed_offset + chunk.uncompressed_size
            if chunk_end <= start or chunk.uncompressed_offset >= end:
                continue
            self._decode(number)

    def need_last(self) -> None:
        self._decode(len(self.chunks) - 1)

    def stock_body(self, export_index: int) -> bytes | None:
        """An object's data as the game shipped it."""
        if not 0 <= export_index < len(self.stock_places):
            return None
        start, size = self.stock_places[export_index]
        end = start + size
        out = bytearray()
        for number, chunk in enumerate(self.chunks):
            c_start = chunk.uncompressed_offset
            c_end = c_start + chunk.uncompressed_size
            if c_end <= start or c_start >= end:
                continue
            self._decode(number)
            body = self.stock[number]
            out += body[max(start, c_start) - c_start:min(end, c_end) - c_start]
        return bytes(out) if len(out) == size else None

    def package(self) -> P.Package:
        """The package as it stands, its tables shared rather than read again."""
        return P.Package(self.summary, bytes(self.flat), self.names, self.imports, self.exports)

    # -- one mod's package patch ------------------------------------------------

    def apply_package_patch(self, tfc, package_name: str, installed_as: dict[int, int]) -> None:
        """What tfcmod.transform does, on the shared buffer.

        Raises tfcmod.TfcModError worded exactly as tfcmod.transform words it.
        """
        from . import tfcmod

        patch = tfcmod._read_patch(tfc, package_name)
        if patch is not None:
            for update in patch.objects:
                if 0 <= update.export_index < len(self.exports):
                    entry = self.exports[update.export_index]
                    self.need(entry.serial_offset, entry.serial_size)
        front = None
        if tfc.mapping is not None:
            front = self.package()
            by_path = T2.textures_by_path(front)
            for entry in tfc.mapping.entries:
                export = by_path.get(entry.texture_id.replace("/", "\\").lower())
                if export is not None:
                    found = self.exports[export]
                    self.need(found.serial_offset, found.serial_size)
        self.need_last()

        if patch is not None:
            package = self.package()
            # As before: the first change to a package needs nothing merged into
            # it; every later one is handed the game's own bodies, so a function
            # an earlier mod changed keeps that change too where they combine.
            bodies = self.stock_body if self.changed else None
            try:
                flat, _ = A.apply(package, patch, bodies)
            except A.ApplyError as problem:
                raise tfcmod.TfcModError(f"{package_name}: {problem}") from None
            self.flat = bytearray(flat)
            self.changed = True

        if tfc.mapping is not None:
            package = self.package()
            local = tfc.local_cache.read_bytes() if tfc.local_cache else b""
            by_path = T2.textures_by_path(package)
            updates = []
            for entry in tfc.mapping.entries:
                export = by_path.get(entry.texture_id.replace("/", "\\").lower())
                if export is None:
                    continue
                installed = installed_as.get(entry.tfc_index, -1) if entry.tfc_mips else -1
                try:
                    updates.append((export, T2.update(package, export, entry, installed, local)))
                except T2.TextureError as problem:
                    raise tfcmod.TfcModError(f"{package_name}: {problem}") from None
            if updates:
                flat, _ = A.apply_textures(package, updates)
                self.flat = bytearray(flat)
                self.changed = True

    # -- one mod's byte edits ---------------------------------------------------

    def find(self, signature: bytes, follows: bytes = b"") -> tuple[int, int]:
        """(where the value starts, where its chunk ends) - bytepatch.find's rules.

        Chunks are searched in order and the first holding the signature wins;
        it must hold it only once. Each chunk is decoded at most once however
        many edits search it.
        """
        for number in range(len(self.chunks)):
            self._decode(number)
            start, end = self._start(number), self._end(number)
            at = self.flat.find(signature, start, end)
            if at < 0:
                continue
            if self.flat.find(signature, at + 1, end) >= 0:
                raise bytepatch.SiteError("those bytes appear more than once in one chunk, so "
                                          "there is no telling which was meant")
            value_at = at + len(signature)
            if follows:
                after = bytes(self.flat[value_at + 1:min(value_at + 1 + len(follows), end)])
                if after != follows:
                    raise bytepatch.SiteError("the bytes after the one to change are not what "
                                              "this mod expects - the game build may have moved on")
            return value_at, end
        raise bytepatch.SiteError("those bytes are not in this package")

    def apply_byte_edits(self, edits, widths: dict[str, int]) -> None:
        """What PackageBytesPatch.transform_target does, on the shared buffer."""
        for edit in edits:
            try:
                value_at, chunk_end = self.find(edit["find"], edit["follows"])
            except bytepatch.SiteError as problem:
                raise ValueError(f"{edit['name']}: {problem}") from None
            at = value_at + edit["skip"]
            width = widths[edit["type"]]
            if at + width > chunk_end:
                raise ValueError(f"{edit['name']}: the value runs past the end of the chunk")
            if edit["type"] == "u8":
                self.flat[at] = edit["value"]
            else:
                struct.pack_into("<i", self.flat, at, edit["value"])
            self.changed = True

    # -- packing ----------------------------------------------------------------

    def pack(self) -> bytes:
        """The finished package, every untouched chunk exactly as the game shipped it."""
        head = self.chunks[0].uncompressed_offset
        if bytes(self.flat[:head]) != P.uncompressed_header(self.raw, self.summary):
            # A change reached the package's own header, which would need the
            # file header rewritten too. Written flat instead - the game reads
            # that - as the old way did in the same case.
            for number in range(len(self.chunks)):
                self._decode(number)
            return bytes(self.flat)
        last = len(self.chunks) - 1
        body_at = self.chunks[0].compressed_offset
        out = bytearray(self.raw[:body_at])     # summary and chunk table, as they were
        entries = []
        for number, chunk in enumerate(self.chunks):
            start = chunk.uncompressed_offset
            size = (len(self.flat) - start) if number == last else chunk.uncompressed_size
            stored = self.raw[chunk.compressed_offset:chunk.compressed_offset + chunk.compressed_size]
            if number not in self.decoded:
                if size != chunk.uncompressed_size:     # grew without being decoded: never
                    self._decode(number)
                else:
                    blob = stored
            if number in self.decoded:
                now = self.flat[start:start + size]
                if size == chunk.uncompressed_size and now == self.stock[number]:
                    blob = stored
                else:
                    blob = bytepatch.encode_chunk(bytes(now),
                                                  bytepatch._chunk_block_size(self.raw, chunk))
            entries.append((start, size, len(out), len(blob)))
            out += blob
        for number, (start, size, offset, length) in enumerate(entries):
            struct.pack_into("<4I", out, self.summary.chunk_table_at + 4 + number * 16,
                             start, size, offset, length)
        return bytes(out)


def build(stock: bytes, target: str, parts, report: Report | None = None) -> bytes:
    """Every part's change to one package, in order, in one pass.

    ``parts`` is [(kind, what, mod id)]: ("tfc", (TfcMod, installed_as)) or
    ("bytes", (edits, widths)), already in the order they are to go in. A
    failure is raised as ValueError naming the mod, worded as the old chain
    words it. Raises package.PackageError, before changing anything, for a
    package this cannot work on - the caller then does it the old way.
    """
    def say(text: str, share: float) -> None:
        if report is not None:
            report(text, share)

    name = Path(target).name
    say(f"{name}: reading the package...", 0.0)
    space = Workspace(stock)
    total = max(len(parts), 1)
    for number, (kind, what, mod_id) in enumerate(parts):
        share = 0.1 + 0.8 * number / total
        try:
            if kind == "tfc":
                say(f"{name}: adding {mod_id} ({number + 1} of {total})...", share)
                tfc, installed_as = what
                space.apply_package_patch(tfc, name, installed_as)
            else:
                say(f"{name}: finding the spots {mod_id} changes ({number + 1} of {total})...",
                    share)
                edits, widths = what
                space.apply_byte_edits(edits, widths)
        except Exception as exc:
            raise ValueError(f"{mod_id}'s change could not be made ({exc})") from exc
    say(f"{name}: packing it back up...", 0.9)
    out = space.pack()
    say(f"{name}: done", 1.0)
    return out
